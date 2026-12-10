"""Turns (location, day, hour [, live traffic]) into the model's feature row.

Every value carries a provenance note so the UI can say exactly where it came
from. Rules mirror the training data (dataset/processed/traffic_cleaned.csv):

* is_peak_hour = 1 for hours 7-10 and 16-19
* time_of_day: Morning 5-11, Afternoon 12-16, Evening 17-20, Night 21-4
* is_weekend  = Saturday / Sunday

Speed, density and incidents come from live traffic when the requested time
is the current hour and a provider answered; otherwise from the historical
medians in models/traffic_baselines.json (training split). No provider
publishes vehicle density, so density is always historical.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
PEAK_HOURS = {7, 8, 9, 10, 16, 17, 18, 19}
LAGOS_OFFSET = timezone(timedelta(hours=1), "WAT")  # Lagos has no daylight saving
MAX_TRAINING_INCIDENTS = 4

_BASELINES = json.loads(
    (Path(__file__).resolve().parents[2] / "models" / "traffic_baselines.json")
    .read_text(encoding="utf-8")
)


def lagos_now() -> datetime:
    return datetime.now(LAGOS_OFFSET)


def time_of_day(hour: int) -> str:
    if 5 <= hour <= 11:
        return "Morning"
    if 12 <= hour <= 16:
        return "Afternoon"
    if 17 <= hour <= 20:
        return "Evening"
    return "Night"


def hour_label(hour: int) -> str:
    h = hour % 12 or 12
    return f"{h}:00 {'AM' if hour < 12 else 'PM'}"


def is_current_slot(day: str, hour: int, now: datetime | None = None) -> bool:
    now = now or lagos_now()
    return DAYS[now.weekday()] == day and now.hour == hour


def next_departure(day: str, hour: int, now: datetime | None = None) -> datetime | None:
    """Next occurrence of day/hour in Lagos time; None if that is right now."""
    now = now or lagos_now()
    if is_current_slot(day, hour, now):
        return None
    days_ahead = (DAYS.index(day) - now.weekday()) % 7
    target = (now + timedelta(days=days_ahead)).replace(
        hour=hour, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=7)
    return target


def baseline(day: str, hour: int) -> dict:
    return _BASELINES["table"][day][str(hour)]


@dataclass
class LiveInputs:
    speed_kmh: float | None = None
    incidents: int | None = None
    source: str = ""
    retrieved_at: str = ""


def build_features(lat: float, lon: float, day: str, hour: int,
                   live: LiveInputs | None = None,
                   include_segment_id: bool = False) -> tuple[dict, dict]:
    """Returns (feature_row, provenance)."""
    base = baseline(day, hour)
    when = f"{day} {hour_label(hour)}"
    hist_note = f"Historical median for {when} (model training data)"

    speed, speed_src = base["avg_speed_kmh"], hist_note
    incidents = int(round(base["incident_rate"]))
    inc_src = f"Typical for {when} (model training data)"

    if live and live.speed_kmh is not None:
        speed = round(live.speed_kmh, 1)
        speed_src = f"Live: {live.source}, {live.retrieved_at}"
    if live and live.incidents is not None:
        incidents = min(live.incidents, MAX_TRAINING_INCIDENTS)
        inc_src = f"Live: {live.source}, {live.retrieved_at}"

    row = {
        "lat": lat, "lon": lon, "hour": hour,
        "avg_speed_kmh": speed,
        "density_veh_per_km": base["density_veh_per_km"],
        "incidents": incidents,
        "day_of_week": day,
        "is_weekend": int(day in ("Saturday", "Sunday")),
        "is_peak_hour": int(hour in PEAK_HOURS),
        "time_of_day": time_of_day(hour),
    }
    if include_segment_id:  # v1 model only; unseen ids are ignored by its encoder
        row = {"segment_id": "UNSEEN", **row}

    derived = "Derived from your selected day and time"
    provenance = {
        "lat": "Geocoded from your location", "lon": "Geocoded from your location",
        "hour": derived, "day_of_week": derived, "is_weekend": derived,
        "is_peak_hour": derived, "time_of_day": derived,
        "avg_speed_kmh": speed_src,
        "density_veh_per_km": hist_note + " (no provider publishes density)",
        "incidents": inc_src,
    }
    return row, provenance
