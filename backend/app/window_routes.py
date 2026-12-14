"""Refine intercampus window transfers with cached walking routes."""
import asyncio
import os
import time

from campus_catalog import CAMPUSES, campus_point
from route_service import RouteUnavailable, route_minutes

_cache: dict[tuple[str, str], tuple[float, int]] = {}
_lock = asyncio.Lock()
CACHE_SECONDS = 24 * 3600


async def _walking_transfer(first: str, second: str) -> int | None:
    if not os.getenv("GEOAPIFY_API_KEY", "").strip() or first not in CAMPUSES or second not in CAMPUSES:
        return None
    pair = (first, second)
    cached = _cache.get(pair)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    async with _lock:
        cached = _cache.get(pair)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        try:
            minutes = await asyncio.to_thread(route_minutes, campus_point(first), campus_point(second), "walking")
        except RouteUnavailable:
            return None
        _cache[pair] = (time.monotonic(), minutes)
        return minutes


async def refine_windows(windows: list[dict], threshold: int) -> list[dict]:
    """Keep windows with enough time after transfer; short windows stay if a shop fits."""
    from food_places import window_food_options
    result = []
    checked_pairs = set()
    for window in windows:
        first, second = window.get("campus_key"), window.get("next_campus_key")
        if first and second and first != second and ((first, second) in checked_pairs or len(checked_pairs) < 3):
            checked_pairs.add((first, second))
            walking = await _walking_transfer(first, second)
            if walking is not None:
                window = {**window, "transfer_minutes": walking + 5,
                          "transfer_source": "Geoapify walk + 5 min reserve"}
                window["available_minutes"] = max(0, window["minutes"] - window["transfer_minutes"])
        available = window.get("available_minutes", window["minutes"])
        options = window_food_options(first, available, threshold=threshold) if first else {"mode": None, "places": [], "shops": []}
        window = {**window, "food": options["places"], "shops": options.get("shops", []),
                  "food_mode": options["mode"], "window_threshold": threshold}
        if available >= threshold or options["mode"] in {"shop", "both"}:
            result.append(window)
    return result
