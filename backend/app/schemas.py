from typing import Literal

from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------- legacy v1
class TrafficPredictionRequest(BaseModel):
    segment_id: str
    lat: float
    lon: float
    hour: int = Field(..., ge=0, le=23)
    avg_speed_kmh: float = Field(..., ge=0)
    density_veh_per_km: float = Field(..., ge=0)
    incidents: int = Field(..., ge=0)

    day_of_week: str
    is_weekend: int = Field(..., ge=0, le=1)
    is_peak_hour: int = Field(..., ge=0, le=1)
    time_of_day: str


class TrafficPredictionResponse(BaseModel):
    congestion_category: str
    confidence: float


# ------------------------------------------------------ simplified requests
Day = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class LocationInput(BaseModel):
    """A place chosen from suggestions (name + lat/lon) or free text (name only)."""
    name: str = Field(..., min_length=1, max_length=200)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    description: str | None = None
    source: str | None = None

    @model_validator(mode="after")
    def _both_or_neither(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat and lon must be given together")
        return self


class SimplePredictionRequest(BaseModel):
    location: LocationInput
    day: Day
    hour: int = Field(..., ge=0, le=23)


class RouteRequest(BaseModel):
    origin: LocationInput
    destination: LocationInput
    day: Day
    hour: int = Field(..., ge=0, le=23)
