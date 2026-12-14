"""Nearby named OSM places. Public Overpass is queried only for known campuses."""
import asyncio
import os
import time
import httpx
from campus_catalog import CAMPUSES

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
_cache: dict[str, tuple[float, list[dict]]] = {}
_lock = asyncio.Lock()
CACHE_SECONDS = 24 * 3600
GEOAPIFY_PLACES_URL = "https://api.geoapify.com/v2/places"


async def _geoapify_places(client: httpx.AsyncClient, campus: dict) -> list[dict]:
    """Use a named-place fallback when the public Overpass instance has no results."""
    key = os.getenv("GEOAPIFY_API_KEY", "").strip()
    if not key:
        return []
    point = f'{campus["lon"]},{campus["lat"]}'
    response = await client.get(GEOAPIFY_PLACES_URL, params={
        "categories": "catering.cafe,catering.restaurant,catering.food_court,education.library",
        "conditions": "named", "filter": f"circle:{point},350",
        "bias": f"proximity:{point}", "limit": 12, "apiKey": key,
    })
    response.raise_for_status()
    categories = {"catering.cafe": "кафе", "catering.restaurant": "столовая/ресторан",
                  "catering.food_court": "столовая", "education.library": "библиотека"}
    found = []
    for feature in response.json().get("features", []):
        properties = feature.get("properties") or {}
        name = str(properties.get("name") or "").strip()
        kinds = properties.get("categories") or []
        category = next((label for kind, label in categories.items()
                         if any(item == kind or item.startswith(kind + ".") for item in kinds)), None)
        if name and category:
            found.append({"name": name[:120], "category": category,
                          "source": "Geoapify / OpenStreetMap", "osm_id": properties.get("place_id")})
    return found[:12]


async def find_places(campus_key: str) -> list[dict]:
    if campus_key not in CAMPUSES:
        return []
    cached = _cache.get(campus_key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    async with _lock:
        cached = _cache.get(campus_key)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        campus = CAMPUSES[campus_key]
        query = (f'[out:json][timeout:8];nwr(around:350,{campus["lat"]},{campus["lon"]})'
                 '["amenity"~"^(cafe|restaurant|food_court|library)$"]["name"];out center 30;')
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(OVERPASS_URL, data={"data": query})
                response.raise_for_status()
                elements = response.json().get("elements", [])
        except (httpx.HTTPError, ValueError):
            elements = []
        places = []
        categories = {"cafe": "кафе", "restaurant": "столовая/ресторан",
                      "food_court": "столовая", "library": "библиотека"}
        for element in elements:
            tags = element.get("tags") or {}
            category = categories.get(tags.get("amenity"))
            name = str(tags.get("name") or "").strip()
            if category and name:
                places.append({"name": name[:120], "category": category,
                               "source": "OpenStreetMap", "osm_id": element.get("id")})
        result = places[:12]
        if not result and os.getenv("GEOAPIFY_API_KEY", "").strip():
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    result = await _geoapify_places(client, campus)
            except (httpx.HTTPError, ValueError, TypeError):
                return cached[1] if cached else []
        _cache[campus_key] = (time.monotonic(), result)
        return result
