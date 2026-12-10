"""Keyless OpenStreetMap-based fallbacks.

* Photon (https://photon.komoot.io) for search/autocomplete and reverse
  geocoding. Photon is built for search-as-you-type; the public instance is
  for fair, low-volume use.
* OSRM (https://project-osrm.org) for road routing. OSRM has NO traffic data:
  its durations are typical free-flow estimates and are labelled as such.

Both public instances are best-effort demo services; point PHOTON_URL /
OSRM_URL at your own instances for heavy production use.
"""

from __future__ import annotations

from app.config import LAGOS_BBOX, LAGOS_CENTER, in_lagos, settings
from app.services.http import ProviderError, get_json
from app.services.providers.base import Place, RouteOption
from app.services.providers.util import road_sequence

PHOTON = "OpenStreetMap (Photon)"
OSRM = "OpenStreetMap (OSRM)"


def _photon_place(feat: dict) -> Place | None:
    lon, lat = feat.get("geometry", {}).get("coordinates", [None, None])[:2]
    p = feat.get("properties", {})
    if lat is None or p.get("countrycode", "NG").upper() != "NG" or not in_lagos(lat, lon):
        return None
    name = p.get("name") or p.get("street")
    if not name:
        return None
    parts = [p.get("street") if p.get("name") else None,
             p.get("district") or p.get("locality"), p.get("city") or p.get("county")]
    desc = ", ".join(dict.fromkeys(x for x in parts if x and x != name))
    return Place(name=name, lat=lat, lon=lon, description=desc,
                 kind=p.get("osm_value") or p.get("type") or "place", source=PHOTON)


async def photon_search(query: str, limit: int = 6) -> list[Place]:
    if not settings.photon_url:
        raise ProviderError(PHOTON, "disabled")
    b = LAGOS_BBOX
    data = await get_json(PHOTON, f"{settings.photon_url}/api/", {
        "q": query, "limit": limit * 2, "lang": "en",
        "lat": LAGOS_CENTER[0], "lon": LAGOS_CENTER[1],
        "bbox": f"{b['min_lon']},{b['min_lat']},{b['max_lon']},{b['max_lat']}",
    })
    places = [p for p in map(_photon_place, data.get("features", [])) if p]
    return places[:limit]


async def photon_reverse(lat: float, lon: float) -> Place | None:
    if not settings.photon_url:
        raise ProviderError(PHOTON, "disabled")
    data = await get_json(PHOTON, f"{settings.photon_url}/reverse",
                          {"lat": lat, "lon": lon, "lang": "en"})
    for feat in data.get("features", []):
        place = _photon_place(feat)
        if place:
            # Prefer a street / neighbourhood over a business name.
            p = feat.get("properties", {})
            area = p.get("district") or p.get("locality") or p.get("city")
            street = p.get("street") or (p.get("name") if p.get("osm_key") == "highway" else None)
            if street or area:
                place.name = ", ".join(x for x in (street, area) if x)
            place.lat, place.lon = lat, lon
            place.kind, place.source = "current", "Device location"
            return place
    return None


async def osrm_routes(origin: tuple[float, float], dest: tuple[float, float]) -> list[RouteOption]:
    if not settings.osrm_url:
        raise ProviderError(OSRM, "disabled")
    coords = f"{origin[1]},{origin[0]};{dest[1]},{dest[0]}"
    data = await get_json(OSRM, f"{settings.osrm_url}/route/v1/driving/{coords}", {
        "alternatives": 2, "overview": "full", "geometries": "geojson", "steps": "true",
    })
    if data.get("code") != "Ok":
        raise ProviderError(OSRM, "no drivable route found between these points")
    out = []
    for r in data.get("routes", [])[:3]:
        pieces = [(st.get("name") or st.get("ref") or "", st.get("distance", 0))
                  for leg in r.get("legs", []) for st in leg.get("steps", [])]
        out.append(RouteOption(
            provider=OSRM,
            distance_m=float(r["distance"]), duration_s=float(r["duration"]),
            points=[[lat, lon] for lon, lat in r["geometry"]["coordinates"]],
            roads=road_sequence(pieces), traffic_kind="none",
        ))
    return out
