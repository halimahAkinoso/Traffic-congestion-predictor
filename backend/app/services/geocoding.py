"""Location search for Lagos: local places list + TomTom / Photon geocoding."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from app.config import in_lagos, settings
from app.services.http import ProviderError, cache
from app.services.providers import osm, traffic_provider
from app.services.providers.base import Place
from app.services.providers.util import haversine_m

log = logging.getLogger(__name__)

_PLACES_FILE = Path(__file__).resolve().parents[1] / "data" / "lagos_places.json"
LOCAL_SOURCE = "Lagos places list (area centre)"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def _load_places() -> list[dict]:
    with open(_PLACES_FILE, encoding="utf-8") as f:
        return json.load(f)["places"]


PLACES = _load_places()


def local_matches(query: str, limit: int = 6) -> list[Place]:
    q = _norm(query)
    if not q:
        return []
    scored = []
    for p in PLACES:
        names = [_norm(p["name"])] + [_norm(a) for a in p.get("aliases", [])]
        if any(n == q for n in names):
            score = 0
        elif any(n.startswith(q) for n in names):
            score = 1
        elif any(f" {q}" in f" {n}" for n in names):
            score = 2
        elif any(q in n for n in names):
            score = 3
        else:
            continue
        scored.append((score, p["name"], p))
    scored.sort(key=lambda t: (t[0], t[1]))
    return [Place(name=p["name"], lat=p["lat"], lon=p["lon"],
                  description=f"{p['kind'].title()}, Lagos", kind=p["kind"],
                  source=LOCAL_SOURCE) for _, _, p in scored[:limit]]


async def _remote_search(query: str, limit: int) -> tuple[list[Place], str | None]:
    key = f"geo:{_norm(query)}:{limit}"
    hit = cache.get(key)
    if hit is not None:
        return hit, None
    live = traffic_provider()
    errors = []
    for name, fn in (("tomtom", live.search if live else None),
                     ("photon", osm.photon_search if settings.photon_url else None)):
        if fn is None:
            continue
        try:
            places = await fn(query, limit)
            cache.set(key, places, settings.geocode_cache_ttl_s)
            return places, None
        except ProviderError as e:
            log.warning("geocoder %s failed: %s", name, e)
            errors.append(f"{e.provider}: {e.reason}")
    return [], ("; ".join(errors) or None)


def _dedupe(places: list[Place], limit: int) -> list[Place]:
    out: list[Place] = []
    for p in places:
        if any(_norm(p.name) == _norm(o.name) and
               haversine_m((p.lat, p.lon), (o.lat, o.lon)) < 1500 for o in out):
            continue
        out.append(p)
    return out[:limit]


async def search(query: str, limit: int = 6) -> dict:
    query = query.strip()
    local = local_matches(query, limit)
    remote, note = ([], None)
    if len(query) >= 3:
        remote, note = await _remote_search(query, limit)
    # Exact/prefix local area matches first, then street/landmark results.
    strong = [p for p in local if _norm(p.name).startswith(_norm(query))]
    weak = [p for p in local if p not in strong]
    results = _dedupe(strong + remote + weak, limit)
    return {"query": query, "results": [p.to_dict() for p in results],
            "geocoder_note": note if not remote and note else None}


async def resolve(query: str) -> Place | None:
    """Best single match for free text (used when the user didn't pick a suggestion)."""
    res = await search(query, limit=1)
    if not res["results"]:
        return None
    return Place(**res["results"][0])


async def reverse(lat: float, lon: float) -> Place:
    if not in_lagos(lat, lon):
        raise ValueError("outside Lagos")
    key = f"rev:{lat:.4f},{lon:.4f}"
    hit = cache.get(key)
    if hit:
        return hit
    live = traffic_provider()
    for fn in (live.reverse if live else None,
               osm.photon_reverse if settings.photon_url else None):
        if fn is None:
            continue
        try:
            place = await fn(lat, lon)
            if place:
                cache.set(key, place, settings.geocode_cache_ttl_s)
                return place
        except ProviderError as e:
            log.warning("reverse geocode failed: %s", e)
    nearest = min(PLACES, key=lambda p: haversine_m((lat, lon), (p["lat"], p["lon"])))
    dist = haversine_m((lat, lon), (nearest["lat"], nearest["lon"]))
    name = f"Near {nearest['name']}" if dist < 4000 else "Current location"
    return Place(name=name, lat=lat, lon=lon, description="Your current location",
                 kind="current", source="Device location")
