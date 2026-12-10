"""Congestion prediction for one location + day + hour."""

from __future__ import annotations

import logging

from app.config import settings
from app.model_service import active_version, model_info, predict_rows
from app.services import features as F
from app.services.http import ProviderError, cache
from app.services.providers import traffic_provider
from app.services.providers.base import FlowReading, Incident, Place

log = logging.getLogger(__name__)

LEVELS = ["Low", "Moderate", "High", "Severe"]
RANK = {c: i for i, c in enumerate(LEVELS)}


def observed_level(flow: FlowReading) -> str:
    """Observed congestion from live speed vs free-flow speed on that road."""
    if flow.road_closure:
        return "Severe"
    ratio = flow.speed_ratio
    if ratio is None:
        return "Unknown"
    if ratio >= 0.85:
        return "Low"
    if ratio >= 0.65:
        return "Moderate"
    if ratio >= 0.45:
        return "High"
    return "Severe"


def _fmt_time(dt) -> str:
    return dt.astimezone(F.LAGOS_OFFSET).strftime("%I:%M %p WAT").lstrip("0")


async def fetch_live(lat: float, lon: float) -> tuple[dict | None, dict]:
    """Current observed conditions around a point, plus a status block."""
    provider = traffic_provider()
    if provider is None:
        return None, {"available": False,
                      "reason": "No live traffic provider is configured on the server."}

    key = f"live:{lat:.4f},{lon:.4f}"
    hit = cache.get(key)
    if hit:
        return hit
    flow, incidents = await provider.live_conditions(lat, lon)

    if isinstance(flow, Exception) and isinstance(incidents, Exception):
        reason = flow.reason if isinstance(flow, ProviderError) else "provider error"
        log.warning("live traffic failed: %s / %s", flow, incidents)
        return None, {"available": False, "reason": f"Live traffic unavailable: {reason}."}

    live: dict = {"source": provider.NAME, "observed": True}
    if isinstance(flow, FlowReading):
        live.update({
            "current_speed_kmh": round(flow.current_speed_kmh, 1),
            "free_flow_speed_kmh": round(flow.free_flow_speed_kmh, 1),
            "speed_ratio": round(flow.speed_ratio, 2) if flow.speed_ratio else None,
            "current_travel_time_s": flow.current_travel_time_s,
            "free_flow_travel_time_s": flow.free_flow_travel_time_s,
            "road_closure": flow.road_closure,
            "data_confidence": flow.confidence,
            "observed_level": observed_level(flow),
            "segment": flow.segment,
            "retrieved_at": flow.retrieved_at.isoformat(),
            "retrieved_at_label": _fmt_time(flow.retrieved_at),
            "flow_source": flow.source,
        })
    else:
        live["flow_error"] = getattr(flow, "reason", "unavailable")

    if isinstance(incidents, list):
        live["incidents"] = [vars(i) for i in incidents[:15]]
        live["incident_count"] = sum(1 for i in incidents if i.counts_as_incident)
        live["incident_source"] = f"{provider.NAME} Traffic Incidents"
    else:
        live["incidents_error"] = getattr(incidents, "reason", "unavailable")

    if "retrieved_at" not in live:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        live["retrieved_at"], live["retrieved_at_label"] = now.isoformat(), _fmt_time(now)

    result = (live, {"available": True, "reason": None})
    cache.set(key, result, settings.traffic_cache_ttl_s)
    return result


def _explain(row: dict, pred: dict, day: str, hour: int, used_live: bool,
             live: dict | None) -> list[str]:
    when = f"{day} at {F.hour_label(hour)}"
    lines = []
    if row["is_peak_hour"]:
        lines.append(f"{F.hour_label(hour)} is within a typical peak travel period "
                     "(7–10 AM or 4–7 PM), when roads are busiest.")
    elif row["time_of_day"] == "Night":
        lines.append("Late-night and early-morning hours usually carry the lightest traffic.")
    else:
        lines.append(f"{F.hour_label(hour)} is outside the main morning and evening peaks.")
    if row["is_weekend"]:
        lines.append(f"{day} is a weekend day.")
    src = "live traffic speed" if used_live else "historical typical speed"
    lines.append(f"The model used a {src} of {row['avg_speed_kmh']} km/h for {when}.")
    if row["incidents"]:
        lines.append(f"{row['incidents']} reported incident(s) nearby were factored in.")
    probs = pred["probabilities"]
    second = sorted(probs, key=probs.get, reverse=True)[1]
    lines.append(f"Most likely level: {pred['category']} "
                 f"({probs[pred['category']] * 100:.0f}%), next most likely: {second} "
                 f"({probs[second] * 100:.0f}%).")
    if live and live.get("observed_level") and live["observed_level"] != "Unknown":
        if used_live:
            lines.append(f"Right now the nearest monitored road is moving at "
                         f"{live['current_speed_kmh']} km/h ({live['observed_level']} observed congestion).")
        else:
            lines.append(f"For comparison, traffic right now is {live['observed_level']} "
                         "on the nearest monitored road; this does not change the forecast "
                         "for your chosen time.")
    return lines


def _recommend(category: str, hour: int, outlook: list[dict], live: dict | None) -> list[str]:
    tips = {
        "Low": "Conditions look favourable for this trip; normal travel time is likely.",
        "Moderate": "Expect some slow-downs. Allow 10–20 minutes of extra travel time.",
        "High": "Heavy traffic is likely. Leave earlier, allow extra time, or compare routes with “Find Best Route”.",
        "Severe": "Severe congestion is likely. Consider travelling at a different time or compare alternative routes.",
    }
    recs = [tips.get(category, "")]
    if RANK.get(category, 0) >= 1:
        nearby = [o for o in outlook if o["hour"] != hour and abs(o["hour"] - hour) <= 3]
        better = [o for o in nearby if RANK[o["category"]] < RANK[category]]
        if better:
            best = min(better, key=lambda o: (RANK[o["category"]], abs(o["hour"] - hour)))
            recs.append(f"Travelling at {best['label']} is predicted to be "
                        f"{best['category']} instead.")
    if live:
        serious = [i for i in live.get("incidents", [])
                   if i["counts_as_incident"] and i["category"] in
                   ("Accident", "Road closed", "Flooding", "Broken-down vehicle", "Road works")]
        if serious:
            i = serious[0]
            recs.append(f"Reported now: {i['category'].lower()}"
                        f"{' on ' + i['road'] if i.get('road') else ''}. Check before you leave.")
    return [r for r in recs if r]


async def predict(place: Place, day: str, hour: int) -> dict:
    now = F.lagos_now()
    current = F.is_current_slot(day, hour, now)
    live, live_status = await fetch_live(place.lat, place.lon)

    live_inputs = None
    if current and live:
        live_inputs = F.LiveInputs(
            speed_kmh=live.get("current_speed_kmh"),
            incidents=live.get("incident_count"),
            source=live["source"], retrieved_at=live["retrieved_at_label"],
        )
    version = active_version()
    seg = version == "v1"
    row, provenance = F.build_features(place.lat, place.lon, day, hour, live_inputs, seg)
    used_live = bool(live_inputs and live_inputs.speed_kmh is not None)

    # Hour-by-hour outlook for the chosen day (historical inputs only).
    outlook_rows = [F.build_features(place.lat, place.lon, day, h, None, seg)[0]
                    for h in range(24)]
    preds = predict_rows([row] + outlook_rows, version)
    pred, outlook_preds = preds[0], preds[1:]
    outlook = [{"hour": h, "label": F.hour_label(h), "category": p["category"],
                "confidence": p["confidence"]} for h, p in enumerate(outlook_preds)]

    if used_live:
        mode = "live"
        mode_label = (f"Prediction uses live traffic from {live['source']} "
                      f"({live['retrieved_at_label']}) plus historical patterns.")
    else:
        mode = "historical"
        if current and not live:
            why = live_status["reason"]
        elif not current:
            why = "Live traffic only describes the current hour."
        else:
            why = "Live speed was unavailable for this road."
        mode_label = (f"Historical/model-based forecast for {day} {F.hour_label(hour)}. {why}")

    return {
        "location": place.to_dict(),
        "travel": {"day": day, "hour": hour, "label": F.hour_label(hour),
                   "is_current_hour": current, "time_of_day": row["time_of_day"],
                   "is_peak_hour": bool(row["is_peak_hour"]),
                   "is_weekend": bool(row["is_weekend"])},
        "prediction": {**pred, "kind": "predicted", "model": model_info(version)},
        "data_mode": mode,
        "data_mode_label": mode_label,
        "live_traffic": live,
        "live_traffic_status": live_status,
        "features": {k: {"value": v, "source": provenance.get(k, "")}
                     for k, v in row.items() if k != "segment_id"},
        "hourly_outlook": outlook,
        "explanation": _explain(row, pred, day, hour, used_live, live),
        "recommendations": _recommend(pred["category"], hour, outlook, live),
        "generated_at": now.isoformat(timespec="seconds"),
    }
