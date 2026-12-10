"""Provider registry.

The rest of the app asks this module for "the traffic provider" instead of
importing a vendor directly, so switching vendors means adding a module with
the same functions (search, reverse, flow, incidents, routes, live_conditions)
and returning it here.
"""

from app.config import settings
from app.services.providers import tomtom


def traffic_provider():
    """The configured live-traffic provider module, or None (model-only mode)."""
    if settings.tomtom_enabled:
        return tomtom
    return None


def status() -> dict:
    live = traffic_provider()
    return {
        "traffic_provider": tomtom.NAME if live else None,
        "live_traffic_configured": live is not None,
        "geocoder": "TomTom Search" if live else
                    ("OpenStreetMap (Photon)" if settings.photon_url else "Lagos places list only"),
        "routing": "TomTom Routing (traffic-aware)" if live else
                   ("OpenStreetMap (OSRM), no traffic data" if settings.osrm_url else None),
    }
