"""Route recommendations between two Lagos locations.

Strategy
--------
1. Ask the traffic provider (TomTom) for up to 3 routes with traffic for the
   chosen departure ("now" = live traffic, a future time = TomTom's historical
   traffic for that time).
2. If no provider is configured or it fails, fall back to OSRM (OpenStreetMap)
   routes, which have NO traffic: durations are free-flow estimates and the
   congestion level is the ML model's prediction along the route.
3. Label routes honestly: the fastest by estimated time; the least congested
   only if it really has less congestion; others as alternatives. A slower
   route is never recommended just for being less congested unless it costs
   only a few minutes more, and the trade-off is spelled out.
"""

from __future__ import annotations

import logging
from collections import Counter

from app.config import settings
from app.model_service import active_version, predict_rows
from app.services import features as F
from app.services.http import ProviderError, cache
from app.services.prediction_service import LEVELS, RANK
from app.services.providers import osm, traffic_provider
from app.services.providers.base import Place, RouteOption
from app.services.providers.util import downsample, haversine_m, sample_along

log = logging.getLogger(__name__)

# Allowed extra time for preferring a less congested route over the fastest.
NEAR_TIE_FACTOR = 1.05
NEAR_TIE_SECONDS = 180


class RoutingUnavailable(Exception):
    pass


def _minutes(s: float) -> int:
    return max(1, round(s / 60))


def _fmt_duration(s: float) -> str:
    m = _minutes(s)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60:02d} min"


def delay_level(r: RouteOption) -> str | None:
    """Observed/forecast congestion from the provider's traffic vs no-traffic time."""
    if not r.no_traffic_duration_s or r.traffic_kind == "none":
        return None
    if any(s.category == "Road closure" for s in r.sections):
        return "Severe"
    ratio = r.duration_s / r.no_traffic_duration_s
    if ratio < 1.15:
        return "Low"
    if ratio < 1.4:
        return "Moderate"
    if ratio < 1.8:
        return "High"
    return "Severe"


def model_level(points: list[list[float]], day: str, hour: int) -> dict:
    """ML prediction at 5 points along the route (historical inputs)."""
    seg = active_version() == "v1"
    rows = [F.build_features(p[0], p[1], day, hour, None, seg)[0]
            for p in sample_along(points, 5)]
    preds = predict_rows(rows)
    counts = Counter(p["category"] for p in preds)
    top = max(counts, key=lambda c: (counts[c], RANK[c]))
    return {"category": top,
            "confidence": round(sum(p["confidence"] for p in preds) / len(preds), 4),
            "samples": [{"lat": p[0], "lon": p[1], "category": pr["category"]}
                        for p, pr in zip(sample_along(points, 5), preds)]}


def _score(route: dict) -> tuple:
    """Lower = less congested. Prefer the provider's measured delay."""
    if route["traffic_delay_s"] is not None and route["traffic_kind"] != "none":
        return (route["traffic_delay_s"] / max(route["duration_s"], 1), 0)
    return (RANK[route["predicted_level"]["category"]], 1)


def _label_routes(routes: list[dict]) -> list[dict]:
    routes.sort(key=lambda r: r["duration_s"])
    fastest = routes[0]
    fastest["label"] = "Fastest Route"
    rest = routes[1:]

    less = None
    if rest:
        cand = min(rest, key=lambda r: (_score(r), r["duration_s"]))
        if _score(cand) < _score(fastest):
            less = cand
            less["label"] = "Less Congested Route"
    alts = [r for r in rest if r is not less]
    for i, r in enumerate(alts):
        r["label"] = "Alternative Route" if len(alts) == 1 or i == 0 else f"Alternative Route {i + 1}"

    ordered = [fastest] + alts[:1] + ([less] if less else []) + alts[1:]
    return ordered[:3]


def _reason(r: dict, fastest: dict) -> str:
    extra = r["duration_s"] - fastest["duration_s"]
    dist_diff = (r["distance_m"] - fastest["distance_m"]) / 1000
    has_delay = r["traffic_delay_s"] is not None and r["traffic_kind"] != "none"
    if r is fastest:
        txt = f"Shortest estimated travel time ({_fmt_duration(r['duration_s'])})"
        if has_delay and r["traffic_delay_s"] >= 60:
            txt += f", including about {_fmt_duration(r['traffic_delay_s'])} of traffic delay"
        return txt + "."
    parts = [f"{_fmt_duration(extra)} slower than the fastest route" if extra >= 60
             else "About the same travel time as the fastest route"]
    if abs(dist_diff) >= 0.3:
        parts.append(f"{abs(dist_diff):.1f} km {'longer' if dist_diff > 0 else 'shorter'}")
    if r["label"].startswith("Less Congested"):
        if has_delay:
            parts.append(f"traffic delay of {_fmt_duration(r['traffic_delay_s'])} vs "
                         f"{_fmt_duration(fastest['traffic_delay_s'] or 0)} on the fastest route")
        else:
            parts.append(f"model predicts {r['predicted_level']['category']} congestion vs "
                         f"{fastest['predicted_level']['category']} on the fastest route")
    return "; ".join(parts) + "."


def _recommend(ordered: list[dict]) -> tuple[dict, str]:
    fastest = ordered[0]
    less = next((r for r in ordered if r["label"].startswith("Less Congested")), None)
    if less:
        extra = less["duration_s"] - fastest["duration_s"]
        if less["duration_s"] <= fastest["duration_s"] * NEAR_TIE_FACTOR or extra <= NEAR_TIE_SECONDS:
            return less, (f"Recommended: {less['label']}. It is only "
                          f"{_fmt_duration(max(extra, 60))} slower but has less congestion, "
                          "so its journey time is less likely to grow.")
        return fastest, (f"Recommended: Fastest Route. The less congested option saves traffic "
                         f"but takes {_fmt_duration(extra)} longer overall, so it is not worth it "
                         "unless you prefer steadier traffic.")
    if len(ordered) == 1:
        return fastest, "Only one valid route was found for this trip."
    return fastest, "Recommended: Fastest Route, the quickest estimated journey."


async def _get_routes(origin: Place, dest: Place, day: str, hour: int):
    o, d = (origin.lat, origin.lon), (dest.lat, dest.lon)
    depart = F.next_departure(day, hour)
    notes = []
    provider = traffic_provider()
    if provider:
        try:
            return await provider.routes(o, d, depart), depart, notes
        except ProviderError as e:
            log.warning("traffic routing failed: %s", e)
            if e.status == 400:
                raise RoutingUnavailable(e.reason)
            notes.append(f"{e.provider} routing unavailable ({e.reason}); "
                         "using OpenStreetMap routes without traffic data.")
    else:
        notes.append("No live traffic provider is configured; routes come from "
                     "OpenStreetMap without traffic data.")
    try:
        return await osm.osrm_routes(o, d), depart, notes
    except ProviderError as e:
        raise RoutingUnavailable(f"Routing service unavailable: {e.reason}.")


async def recommend(origin: Place, dest: Place, day: str, hour: int) -> dict:
    if haversine_m((origin.lat, origin.lon), (dest.lat, dest.lon)) < 200:
        raise RoutingUnavailable("Start and destination are the same place.")

    key = f"route:{origin.lat:.4f},{origin.lon:.4f}:{dest.lat:.4f},{dest.lon:.4f}:{day}:{hour}"
    hit = cache.get(key)
    if hit:
        return hit

    options, depart, notes = await _get_routes(origin, dest, day, hour)
    if not options:
        raise RoutingUnavailable("No drivable route was found between these locations.")

    routes = []
    for i, r in enumerate(options):
        predicted = model_level(r.points, day, hour)
        observed = delay_level(r)
        routes.append({
            "id": f"route-{i + 1}",
            "name": ("via " + " → ".join(r.roads)) if r.roads else f"Route {i + 1}",
            "roads": r.roads,
            "distance_m": round(r.distance_m),
            "distance_km": round(r.distance_m / 1000, 1),
            "duration_s": round(r.duration_s),
            "duration_label": _fmt_duration(r.duration_s),
            "no_traffic_duration_s": round(r.no_traffic_duration_s) if r.no_traffic_duration_s else None,
            "traffic_delay_s": round(r.traffic_delay_s) if r.traffic_delay_s is not None else None,
            "traffic_kind": r.traffic_kind,
            "traffic_level": observed,
            "predicted_level": predicted,
            "condition": observed or predicted["category"],
            "condition_source": (
                f"{r.provider}, live traffic" if r.traffic_kind == "live" else
                f"{r.provider}, typical traffic for departure time" if r.traffic_kind == "historical_provider"
                else "ML model prediction (no traffic data from the routing service)"),
            "incident_count": sum(1 for s in r.sections if s.category != "Jam"),
            "jam_count": sum(1 for s in r.sections if s.category == "Jam"),
            "sections": [{"category": s.category, "delay_s": s.delay_s,
                          "speed_kmh": s.speed_kmh, "points": downsample(s.points, 60)}
                         for s in r.sections],
            "points": downsample(r.points),
            "provider": r.provider,
        })

    ordered = _label_routes(routes)
    fastest = ordered[0]
    for r in ordered:
        r["reason"] = _reason(r, fastest)
    best, why = _recommend(ordered)
    for r in ordered:
        r["recommended"] = r is best

    kind = ordered[0]["traffic_kind"]
    if kind == "live":
        mode_label = f"Travel times include live traffic from {ordered[0]['provider']}."
    elif kind == "historical_provider":
        mode_label = (f"Travel times use {ordered[0]['provider']}'s typical traffic for "
                      f"{day} {F.hour_label(hour)} (not live).")
    else:
        mode_label = ("No traffic data: travel times are free-flow estimates from "
                      "OpenStreetMap and congestion is the ML model's historical prediction. "
                      "Real journeys in traffic will likely take longer.")

    result = {
        "origin": origin.to_dict(), "destination": dest.to_dict(),
        "travel": {"day": day, "hour": hour, "label": F.hour_label(hour),
                   "departure": depart.isoformat() if depart else "now"},
        "routes": ordered,
        "recommended_id": best["id"],
        "recommendation": why,
        "data_mode": kind,
        "data_mode_label": mode_label,
        "notes": notes + ([] if len(ordered) > 1 else
                          ["Only one route was returned, so no alternatives are shown."]),
        "levels": LEVELS,
    }
    cache.set(key, result, settings.traffic_cache_ttl_s)
    return result
