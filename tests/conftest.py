"""Test runtime compatibility for Python 3.13 on restricted Windows hosts."""
import asyncio
import sys


if sys.platform == "win32" and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


import pytest


@pytest.fixture(autouse=True)
def _clear_weather_cache():
    """Кэш прогноза погоды глобальный; сбрасываем его перед каждым тестом."""
    try:
        from backend.app import services as _services
        cache = getattr(_services, "_WEATHER_CACHE", None)
        if isinstance(cache, dict):
            cache.clear()
    except Exception:
        pass
