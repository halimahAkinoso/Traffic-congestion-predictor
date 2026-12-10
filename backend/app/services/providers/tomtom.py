"""TomTom provider: Search (geocoding), Traffic Flow, Traffic Incidents, Routing.

Docs:
  https://docs.tomtom.com/search-api/
  https://docs.tomtom.com/traffic-api/
  https://docs.tomtom.com/routing-api/

The API key is read from the TOMTOM_API_KEY environment variable and is only
ever sent to api.tomtom.com.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from urllib.parse import quote

from app.config import LAGOS_CENTER, in_lagos, settings
from app.services.http import ProviderError, get_json
from app.services.providers.base import (
    FlowReading, Incident, Place, RouteOption, TrafficSection,
)
from app.services.providers.util import road_sequence

NAME = "TomTom"
BASE = "https://api.tomtom.com"

# https://docs.tomtom.com/traffic-api/documentation/traffic-incidents/incident-details
ICON_CATEGORIES = {
    0: "Unknown", 1: "Accident", 2: "Fog", 3: "Dangerous conditions", 4: "Rain",
    5: "Ice", 6: "Jam", 7: "Lane closed", 8: "Road closed", 9: "Road works",
    10: "Wind", 11: "Flooding", 14: "Broken-down vehicle",
}
MAGNITUDE = {0: "Unknown", 1: "Minor", 2: "Moderate", 3: "Major", 4: "Undefined"}
SECTION_CATEGORY = {
    "JAM": "Jam", "ROAD_WORK": "Road works", "ROAD_CLOSURE": "Road closure",
    "OTHER": "Other incident",
}
INCIDENT_FIELDS = (
    "{incidents{type,geometry{type,coordinates},properties{iconCategory,"
    "magnitudeOfDelay,events{description},from,to,delay,roadNumbers}}}"
)


def _key() -> dict:
    if not settings.tomtom_api_key:
        raise ProviderError(NAME, "no API key configured")
    return {"key": settings.tomtom_api_key}


# ---------------------------------------------------------------- geocoding
async def search(query: str, limit: int = 6) -> list[Place]:
    lat, lon = LAGOS_CENTER
    data = await get_json(NAME, f"{BASE}/search/2/search/{quote(query)}.json", {
        **_key(), "countrySet": "NG", "lat": lat, "lon": lon, "radius": 70000,
        "limit": limit * 2, "typeahead": "true", "language": "en-GB",
    })
    places = []
    for r in data.get("results", []):
        pos = r.get("position") or {}
        plat, plon = pos.get("lat"), pos.get("lon")
        if plat is None or not in_lagos(plat, plon):
            continue
        addr = r.get("address", {})
        name = (r.get("poi") or {}).get("name") or addr.get("streetName") \
            or addr.get("municipalitySubdivision") or addr.get("freeformAddress", query)
        places.append(Place(
            name=name, lat=plat, lon=plon,
            description=addr.get("freeformAddress", ""),
            kind=(r.get("type") or "place").lower(), source="TomTom Search",
        ))
    return places[:limit]


async def reverse(lat: float, lon: float) -> Place | None:
    data = await get_json(NAME, f"{BASE}/search/2/reverseGeocode/{lat},{lon}.json",
                          {**_key(), "language": "en-GB"})
    for a in data.get("addresses", []):
        addr = a.get("address", {})
        name = addr.get("street") or addr.get("municipalitySubdivision") \
            or addr.get("freeformAddress")
        if name:
            return Place(name=name, lat=lat, lon=lon,
                         description=addr.get("freeformAddress", ""),
                         kind="address", source="TomTom Search")
    return None


# ------------------------------------------------------------ traffic flow
async def flow(lat: float, lon: float) -> FlowReading:
    try:
        data = await get_json(
            NAME, f"{BASE}/traffic/services/4/flowSegmentData/absolute/10/json",
            {**_key(), "point": f"{lat},{lon}", "unit": "KMPH"},
        )
    except ProviderError as e:
        if e.status == 400:  # "Point too far from nearest existing segment"
            raise ProviderError(NAME, "no traffic-monitored road near this point", 400)
        raise
    seg = data.get("flowSegmentData") or {}
    if "currentSpeed" not in seg:
        raise ProviderError(NAME, "no flow data for this road")
    coords = (seg.get("coordinates") or {}).get("coordinate", [])
    return FlowReading(
        current_speed_kmh=float(seg["currentSpeed"]),
        free_flow_speed_kmh=float(seg.get("freeFlowSpeed") or 0),
        current_travel_time_s=seg.get("currentTravelTime"),
        free_flow_travel_time_s=seg.get("freeFlowTravelTime"),
        confidence=seg.get("confidence"),
        road_closure=bool(seg.get("roadClosure")),
        road_class=seg.get("frc"),
        segment=[[c["latitude"], c["longitude"]] for c in coords],
        source="TomTom Traffic Flow",
        retrieved_at=datetime.now(timezone.utc),
    )


# -------------------------------------------------------- traffic incidents
def _incident_point(geometry: dict) -> tuple[float, float] | None:
    coords = geometry.get("coordinates")
    if not coords:
        return None
    if geometry.get("type") == "Point":
        lon, lat = coords[:2]
    else:  # LineString: use the middle vertex
        lon, lat = coords[len(coords) // 2][:2]
    return lat, lon


async def incidents(min_lat, min_lon, max_lat, max_lon) -> list[Incident]:
    data = await get_json(NAME, f"{BASE}/traffic/services/5/incidentDetails", {
        **_key(), "bbox": f"{min_lon},{min_lat},{max_lon},{max_lat}",
        "fields": INCIDENT_FIELDS, "language": "en-GB",
        "timeValidityFilter": "present",
    })
    out = []
    for feat in data.get("incidents", []):
        props = feat.get("properties", {})
        pt = _incident_point(feat.get("geometry") or {})
        if not pt:
            continue
        cat = ICON_CATEGORIES.get(props.get("iconCategory"), "Unknown")
        events = props.get("events") or []
        desc = events[0].get("description") if events else cat
        road = ", ".join(props.get("roadNumbers") or []) or \
            " → ".join(x for x in (props.get("from"), props.get("to")) if x) or None
        out.append(Incident(
            category=cat, description=desc or cat, lat=pt[0], lon=pt[1],
            delay_s=props.get("delay"),
            magnitude=MAGNITUDE.get(props.get("magnitudeOfDelay")),
            road=road, counts_as_incident=cat not in ("Jam", "Unknown"),
        ))
    return out


# ------------------------------------------------------------------ routing
def _parse_route(r: dict, traffic_kind: str) -> RouteOption:
    s = r.get("summary", {})
    points = [[p["latitude"], p["longitude"]]
              for leg in r.get("legs", []) for p in leg.get("points", [])]

    sections = []
    for sec in r.get("sections", []):
        if sec.get("sectionType") != "TRAFFIC":
            continue
        a, b = sec.get("startPointIndex", 0), sec.get("endPointIndex", 0)
        sections.append(TrafficSection(
            category=SECTION_CATEGORY.get(sec.get("simpleCategory"), "Slow traffic"),
            points=points[a:b + 1], delay_s=sec.get("delayInSeconds"),
            speed_kmh=sec.get("effectiveSpeedInKmh"),
        ))

    instr = (r.get("guidance") or {}).get("instructions", [])
    pieces = []
    for i, ins in enumerate(instr):
        name = ins.get("street") or ", ".join(ins.get("roadNumbers") or [])
        nxt = instr[i + 1]["routeOffsetInMeters"] if i + 1 < len(instr) \
            else s.get("lengthInMeters", 0)
        pieces.append((name, max(0, nxt - ins.get("routeOffsetInMeters", 0))))

    no_traffic = s.get("noTrafficTravelTimeInSeconds")
    return RouteOption(
        provider="TomTom Routing",
        distance_m=float(s.get("lengthInMeters", 0)),
        duration_s=float(s.get("travelTimeInSeconds", 0)),
        no_traffic_duration_s=float(no_traffic) if no_traffic else None,
        traffic_delay_s=float(s.get("trafficDelayInSeconds", 0)),
        points=points, roads=road_sequence(pieces), sections=sections,
        traffic_kind=traffic_kind,
    )


async def routes(origin: tuple[float, float], dest: tuple[float, float],
                 depart_at: datetime | None) -> list[RouteOption]:
    """depart_at=None means 'now' (live traffic); a future time uses TomTom's
    historical traffic model for that departure time."""
    path = f"{origin[0]},{origin[1]}:{dest[0]},{dest[1]}"
    params = {
        **_key(), "traffic": "true", "maxAlternatives": 2,
        "alternativeType": "anyRoute", "routeType": "fastest", "travelMode": "car",
        "sectionType": "traffic", "instructionsType": "text",
        "computeTravelTimeFor": "all", "routeRepresentation": "polyline",
        "departAt": depart_at.isoformat(timespec="seconds") if depart_at else "now",
    }
    try:
        data = await get_json(NAME, f"{BASE}/routing/1/calculateRoute/{path}/json", params)
    except ProviderError as e:
        if e.status == 400:
            raise ProviderError(NAME, "no drivable route found between these points", 400)
        raise
    kind = "live" if depart_at is None else "historical_provider"
    return [_parse_route(r, kind) for r in data.get("routes", [])]


async def live_conditions(lat: float, lon: float, radius_deg: float = 0.015):
    """Flow + incidents around a point, fetched concurrently.

    Returns (flow | ProviderError, incidents | ProviderError)."""
    f, i = await asyncio.gather(
        flow(lat, lon),
        incidents(lat - radius_deg, lon - radius_deg, lat + radius_deg, lon + radius_deg),
        return_exceptions=True,
    )
    return f, i
