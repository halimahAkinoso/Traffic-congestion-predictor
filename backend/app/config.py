"""Runtime configuration, read from environment variables (and a local .env).

Secrets such as TOMTOM_API_KEY live only here on the backend and are never
returned by any endpoint.
"""

from dataclasses import dataclass, field
import os

from dotenv import load_dotenv

load_dotenv()


def _list(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


DEFAULT_CORS = ",".join([
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://traffic-congestion-predictor-app.netlify.app",
])


@dataclass(frozen=True)
class Settings:
    # "tomtom" enables live traffic, routing with traffic and geocoding.
    # "none" runs on the ML model + historical baselines only.
    traffic_provider: str = os.getenv("TRAFFIC_PROVIDER", "tomtom").lower()
    tomtom_api_key: str = os.getenv("TOMTOM_API_KEY", "")

    # Keyless fallbacks (OpenStreetMap based). Set to "" to disable.
    photon_url: str = os.getenv("PHOTON_URL", "https://photon.komoot.io")
    osrm_url: str = os.getenv("OSRM_URL", "https://router.project-osrm.org")

    model_version: str = os.getenv("MODEL_VERSION", "v2").lower()
    http_timeout_s: float = float(os.getenv("HTTP_TIMEOUT_SECONDS", "8"))
    traffic_cache_ttl_s: int = int(os.getenv("TRAFFIC_CACHE_TTL_SECONDS", "120"))
    geocode_cache_ttl_s: int = int(os.getenv("GEOCODE_CACHE_TTL_SECONDS", "86400"))

    cors_origins: list[str] = field(
        default_factory=lambda: _list(os.getenv("CORS_ORIGINS", DEFAULT_CORS))
    )

    @property
    def tomtom_enabled(self) -> bool:
        return self.traffic_provider == "tomtom" and bool(self.tomtom_api_key)


settings = Settings()

# Lagos State bounding box (generous). Used to keep search and requests in Lagos.
LAGOS_BBOX = {"min_lat": 6.35, "max_lat": 6.75, "min_lon": 2.70, "max_lon": 4.40}
LAGOS_CENTER = (6.5244, 3.3792)
LAGOS_TZ = "Africa/Lagos"


def in_lagos(lat: float, lon: float) -> bool:
    b = LAGOS_BBOX
    return b["min_lat"] <= lat <= b["max_lat"] and b["min_lon"] <= lon <= b["max_lon"]
