"""Geoapify geocoding and routing. Never log request URLs or coordinates."""
import math
import os
import threading
import time
import httpx
from campus_catalog import CAMPUSES, campus_point

GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
ROUTE_URL = "https://api.geoapify.com/v1/routing"
_lock = threading.Lock()
_last_request = 0.0

# Geoapify завышает время в пути (закладывает ожидание транспорта и пробки «с запасом»).
# По факту дорога занимает примерно на четверть меньше, поэтому результат уменьшаем на 25%.
# 0.75 — «резать на 25%»; поставьте 1.0, чтобы вернуть исходные значения.
GEOAPIFY_TIME_FACTOR = 0.75

class RouteUnavailable(Exception):
    pass

def format_travel_time(minutes) -> str:
    """71 -> '1 час. 11 мин.', 45 -> '45 мин.', 120 -> '2 час.' (единый формат времени в пути для бота и Mini App)."""
    total = max(0, int(round(float(minutes))))
    hours, mins = divmod(total, 60)
    parts = []
    if hours:
        parts.append(f"{hours} час.")
    if mins or not hours:
        parts.append(f"{mins} мин.")
    return " ".join(parts)

def _request(url, params):
    global _last_request
    key = os.getenv("GEOAPIFY_API_KEY", "").strip()
    if not key:
        raise RouteUnavailable("Geoapify API key is not configured")
    # Keep this process below the Free plan's five requests per second.
    with _lock:
        delay = 0.25 - (time.monotonic() - _last_request)
        if delay > 0:
            time.sleep(delay)
        _last_request = time.monotonic()
        try:
            response = httpx.get(url, params={**params, "apiKey": key}, timeout=12)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise RouteUnavailable("Geoapify request limit reached; try later") from None
            raise RouteUnavailable("Geoapify service is unavailable") from None
        except (httpx.HTTPError, TimeoutError, ValueError):
            raise RouteUnavailable("Geoapify service is unavailable") from None

def _point(point):
    try:
        lat, lon = map(float, point)
    except (TypeError, ValueError) as exc:
        raise RouteUnavailable("Invalid coordinates") from exc
    if not all(map(math.isfinite, (lat, lon))) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise RouteUnavailable("Invalid coordinates")
    return lat, lon

def geocode_address(address):
    if not address or len(address.strip()) < 8 or not any(c.isdigit() for c in address):
        raise RouteUnavailable("Enter a full home address with a building number")
    data = _request(GEOCODE_URL, {"text": address.strip(), "format": "json", "limit": 1})
    try:
        result = data["results"][0]
        return _point((result["lat"], result["lon"]))
    except (KeyError, IndexError, TypeError, RouteUnavailable) as exc:
        raise RouteUnavailable("Address was not recognized by Geoapify") from exc

def route_minutes(start, destination, travel_mode):
    start, destination = _point(start), _point(destination)
    if travel_mode not in {"personal", "public_transport", "walking"}:
        raise RouteUnavailable("Unknown travel mode")
    mode = {"personal": "drive", "public_transport": "transit", "walking": "walk"}[travel_mode]
    params = {"waypoints": f"{start[0]},{start[1]}|{destination[0]},{destination[1]}", "mode": mode}
    data = _request(ROUTE_URL, params)
    try:
        seconds = float(data["features"][0]["properties"]["time"])
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("invalid duration")
        minutes = max(1, math.ceil(seconds / 60))
        # Пешую оценку не трогаем: Geoapify считает её по пешеходной сетке, ожидания там нет.
        # Завышение касается транспорта и авто (ожидание, пробки), поэтому режем только их.
        if mode in {"transit", "drive"}:
            minutes = max(1, int(math.floor(minutes * GEOAPIFY_TIME_FACTOR + 0.5)))
        return minutes
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        label = {"transit": "public transport", "drive": "car", "walk": "walking"}[mode]
        raise RouteUnavailable(f"Geoapify has no {label} route for these coordinates") from exc

def estimate_all(address, travel_mode):
    point = geocode_address(address)
    return point, {key: route_minutes(point, campus_point(key), travel_mode) for key in CAMPUSES}
