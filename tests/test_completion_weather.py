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
