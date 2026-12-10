"""Provider-neutral data types.

Every external provider (TomTom, OSRM, Photon, ...) converts its own response
format into these types, so the rest of the app never depends on one vendor.
To add a provider (e.g. HERE or Google Routes) implement the same methods and
register it in ``providers/__init__.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime


@dataclass
class Place:
    name: str
    lat: float
    lon: float
    description: str = ""
    kind: str = "place"
    source: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class FlowReading:
    """Observed traffic on the road segment nearest a point."""
    current_speed_kmh: float
    free_flow_speed_kmh: float
    current_travel_time_s: int | None
    free_flow_travel_time_s: int | None
    confidence: float | None
    road_closure: bool
    road_class: str | None
    segment: list[list[float]]  # [[lat, lon], ...]
    source: str
    retrieved_at: datetime

    @property
    def speed_ratio(self) -> float | None:
        if not self.free_flow_speed_kmh:
            return None
        return self.current_speed_kmh / self.free_flow_speed_kmh


@dataclass
class Incident:
    category: str          # e.g. "Accident", "Road closed", "Jam"
    description: str
    lat: float
    lon: float
    delay_s: int | None
    magnitude: str | None  # "Minor", "Moderate", "Major", ...
    road: str | None
    counts_as_incident: bool  # False for plain congestion ("Jam")


@dataclass
class TrafficSection:
    category: str          # "Jam", "Road works", "Road closure", ...
    points: list[list[float]]
    delay_s: int | None
    speed_kmh: float | None


@dataclass
class RouteOption:
    provider: str
    distance_m: float
    duration_s: float
    points: list[list[float]]                  # full polyline [[lat, lon], ...]
    roads: list[str] = field(default_factory=list)
    no_traffic_duration_s: float | None = None
    traffic_delay_s: float | None = None
    sections: list[TrafficSection] = field(default_factory=list)
    traffic_kind: str = "none"   # "live" | "historical_provider" | "none"
