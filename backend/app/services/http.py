"""Shared HTTP client, provider errors and a small in-process TTL cache."""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any

import httpx

from app.config import settings


class ProviderError(Exception):
    """A traffic/geocoding/routing provider could not answer.

    ``reason`` is a short, user-safe explanation (never contains the API key).
    """

    def __init__(self, provider: str, reason: str, status: int | None = None):
        super().__init__(f"{provider}: {reason}")
        self.provider = provider
        self.reason = reason
        self.status = status


class TTLCache:
    def __init__(self, max_items: int = 512):
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._max = max_items

    def get(self, key: str):
        item = self._data.get(key)
        if not item:
            return None
        expires, value = item
        if expires < time.monotonic():
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: Any, ttl_s: float):
        self._data[key] = (time.monotonic() + ttl_s, value)
        self._data.move_to_end(key)
        while len(self._data) > self._max:
            self._data.popitem(last=False)


cache = TTLCache()

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=settings.http_timeout_s,
            headers={"User-Agent": "LagosTrafficPredictor/2.0"},
        )
    return _client


async def close_client():
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def get_json(provider: str, url: str, params: dict | None = None) -> Any:
    """GET a JSON document, translating failures into ProviderError."""
    try:
        resp = await client().get(url, params=params)
    except httpx.TimeoutException:
        raise ProviderError(provider, "the service timed out")
    except httpx.HTTPError:
        raise ProviderError(provider, "the service could not be reached")

    if resp.status_code == 429:
        raise ProviderError(provider, "rate limit reached, try again shortly", 429)
    if resp.status_code in (401, 403):
        raise ProviderError(provider, "API key rejected or not authorised", resp.status_code)
    if resp.status_code >= 400:
        raise ProviderError(provider, f"request failed (HTTP {resp.status_code})", resp.status_code)
    try:
        return resp.json()
    except ValueError:
        raise ProviderError(provider, "returned an unreadable response")
