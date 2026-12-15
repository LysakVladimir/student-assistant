import asyncio
from types import SimpleNamespace
from unittest.mock import patch
from backend.app.services import get_weather_forecast


def test_weather_reuses_saved_home_coordinates():
    user=SimpleNamespace(id=2,home_address='Санкт-Петербург, улица Тестовая, 1',timezone='Europe/Moscow')
    route=SimpleNamespace(home_lat=59.9,home_lon=30.3)
    class Query:
        def filter_by(self,**kw):
            assert kw['user_id']==2 and kw['provider']=='Geoapify'
            return self
        def first(self): return route
    class DB:
        def query(self,_): return Query()
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'current':{'time':'2026-12-09T09:00','temperature_2m':2,'weather_code':0},'hourly':{'time':[]},'daily':{'time':[]}}
    class Client:
        def __init__(self,**kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*exc): pass
        async def get(self,url,params):
            assert 'geocoding' not in url
            assert params['latitude']==59.9 and params['longitude']==30.3
            return Response()
    with patch('backend.app.services.httpx.AsyncClient',Client):
        result=asyncio.run(get_weather_forecast(user,DB()))
    assert result['available'] and result['place']=='Санкт-Петербург'


def test_weather_failure_logs_reason_without_coordinates(caplog):
    """При сбое Open-Meteo в лог пишется причина (тип/HTTP-код), но не адрес/координаты."""
    import logging as _logging
    from types import SimpleNamespace
    user = SimpleNamespace(id=3, home_address="Санкт-Петербург, улица Тайная, 1", timezone="Europe/Moscow")

    class DB:
        def query(self, _):
            class Q:
                def filter_by(self, **kw): return self
                def first(self): return None
            return Q()

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *exc): pass
        async def get(self, url, params):
            raise OSError("network down")

    with caplog.at_level(_logging.WARNING, logger="backend.app.services"):
        with patch("backend.app.services.httpx.AsyncClient", Client):
            result = asyncio.run(get_weather_forecast(user, DB()))
    assert result["available"] is False
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "OSError" in logged
    assert "59.9" not in logged and "Тайная" not in logged


def test_weather_retries_429_then_succeeds():
    """Один 429 от Open-Meteo не должен ломать прогноз — делается ретрай."""
    import backend.app.services as svc

    class Resp:
        def __init__(self, code, payload=None):
            self.status_code = code; self._p = payload
        def raise_for_status(self): pass
        def json(self): return self._p

    calls = {"geo": 0, "fc": 0}
    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, url, params):
            if "geocoding" in url:
                calls["geo"] += 1
                return Resp(200, {"results": [{"name": "Санкт-Петербург", "admin1": "СПб", "latitude": 59.9, "longitude": 30.3}]})
            calls["fc"] += 1
            if calls["fc"] == 1:
                return Resp(429, {"error": True})   # первый запрос прогноза — лимит
            return Resp(200, {"current": {"time": "2026-12-15T09:00", "temperature_2m": 1, "weather_code": 0},
                              "hourly": {"time": [], "temperature_2m": [], "precipitation_probability": [], "weather_code": []},
                              "daily": {"time": []}})

    user = SimpleNamespace(id=5, home_address="Санкт-Петербург, улица Тестовая, 1", timezone="Europe/Moscow")
    with patch("backend.app.services.httpx.AsyncClient", Client):
        result = asyncio.run(svc.get_weather_forecast(user))
    assert result["available"] is True
    assert calls["fc"] == 2  # первый forecast — 429, ретрай — 200


def test_weather_falls_back_to_wttr_when_open_meteo_fails():
    """Если Open-Meteo недоступен (429/5xx), прогноз берётся из wttr.in."""
    import json
    from pathlib import Path
    import backend.app.services as svc
    fixture = json.loads((Path(__file__).parent / "fixtures" / "wttr_spb.json").read_text(encoding="utf-8"))

    class Resp:
        def __init__(self, code, payload=None):
            self.status_code = code; self._p = payload
        def raise_for_status(self): pass
        def json(self): return self._p

    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, url, params):
            if "wttr.in" in url:
                return Resp(200, fixture)
            return Resp(429, {"error": True})

    user = SimpleNamespace(id=6, home_address="Санкт-Петербург, улица Тестовая, 1", timezone="Europe/Moscow")
    with patch("backend.app.services.httpx.AsyncClient", Client):
        result = asyncio.run(svc.get_weather_forecast(user))
    assert result["available"] is True
    assert result["source"] == "wttr.in"
    assert result["current"]["temperature"] == -7.0
    assert result["current"]["label"]
    assert result["hours"] and result["hours"][0]["time"] == "00:00"
    assert len(result["days"]) >= 1 and result["days"][0]["weekday"] == "Вторник"
    assert result["advice"]


def test_weather_is_cached_between_calls():
    """Повторный вызов для того же города не дёргает сеть второй раз (кэш 10 минут)."""
    import backend.app.services as svc

    class Resp:
        def __init__(self, code, payload): self.status_code = code; self._p = payload
        def raise_for_status(self): pass
        def json(self): return self._p

    calls = {"n": 0}
    class Client:
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, url, params):
            calls["n"] += 1
            if "geocoding" in url:
                return Resp(200, {"results": [{"name": "Санкт-Петербург", "admin1": "СПб", "latitude": 59.9, "longitude": 30.3}]})
            return Resp(200, {"current": {"time": "2026-12-15T09:00", "temperature_2m": -3, "weather_code": 0},
                              "hourly": {"time": [], "temperature_2m": [], "precipitation_probability": [], "weather_code": []},
                              "daily": {"time": []}})

    user = SimpleNamespace(id=7, home_address="Санкт-Петербург, улица Кэш, 1", timezone="Europe/Moscow")
    with patch("backend.app.services.httpx.AsyncClient", Client):
        first = asyncio.run(svc.get_weather_forecast(user))
        second = asyncio.run(svc.get_weather_forecast(user))
    assert first["available"] and second["available"]
    assert calls["n"] == 2  # geo + forecast один раз, второй вызов из кэша
