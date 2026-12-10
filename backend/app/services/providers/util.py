"""Small geometry/text helpers shared by providers."""

from __future__ import annotations

import math


def road_sequence(pieces: list[tuple[str, float]], max_roads: int = 4) -> list[str]:
    """Turn (road name, metres driven on it) pieces into the main road sequence.

    Keeps the roads that carry the most distance, in driving order.
    """
    totals: dict[str, float] = {}
    order: list[str] = []
    for name, length in pieces:
        name = (name or "").strip()
        if not name:
            continue
        if name not in totals:
            order.append(name)
            totals[name] = 0.0
        totals[name] += length
    top = set(sorted(totals, key=totals.get, reverse=True)[:max_roads])
    return [n for n in order if n in top]


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + \
        math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def downsample(points: list[list[float]], max_points: int = 300) -> list[list[float]]:
    if len(points) <= max_points:
        return points
    step = len(points) / (max_points - 1)
    out = [points[int(i * step)] for i in range(max_points - 1)]
    out.append(points[-1])
    return out


def sample_along(points: list[list[float]], n: int = 5) -> list[list[float]]:
    """n evenly spaced points along a polyline (by vertex index)."""
    if not points:
        return []
    if len(points) <= n:
        return points
    return [points[round(i * (len(points) - 1) / (n - 1))] for i in range(n)]
