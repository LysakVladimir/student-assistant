from types import SimpleNamespace
from unittest.mock import patch
import asyncio

from backend.app.services import find_windows
from backend.app.places import find_places, _cache
from backend.app.window_routes import refine_windows, _cache as transfer_cache


def test_window_excludes_intercampus_transfer_and_respects_threshold():
    a=SimpleNamespace(end_time="10:00",room="Гастелло 15",campus="")
    b=SimpleNamespace(start_time="12:00",room="Ленсовета 14",campus="")
    window=find_windows([a,b],threshold=40)[0]
    assert window["minutes"]==120
    assert window["transfer_minutes"]>0
    assert window["available_minutes"]==120-window["transfer_minutes"]
    # Окно ниже порога всё равно показывается, если в нём есть куда сходить за перекусом
    # (режим «shop»), но без include_candidates слишком короткое окно отбрасывается.
    short=find_windows([a,b],threshold=window["available_minutes"]+1)
    assert len(short)==1 and short[0]["food_mode"]=="shop"
    assert len(find_windows([a,b],threshold=window["available_minutes"]+1,include_candidates=True))==1


def test_places_only_named_osm_entries_and_cache():
    _cache.clear()
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"elements":[{"id":1,"tags":{"amenity":"cafe","name":"Cafe A"}},
                                             {"id":2,"tags":{"amenity":"library","name":"Library B"}},
                                             {"id":3,"tags":{"amenity":"cafe"}}]}
    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,*args,**kwargs): return Response()
    with patch("backend.app.places.httpx.AsyncClient",return_value=Client()) as client:
        first=asyncio.run(find_places("morskaya"))
        second=asyncio.run(find_places("morskaya"))
    assert [p["name"] for p in first]==["Cafe A","Library B"]
    assert second==first and client.call_count==1


def test_places_falls_back_to_geoapify_when_overpass_is_empty(monkeypatch):
    _cache.clear()
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")
    requests=[]
    class Response:
        def __init__(self, payload): self.payload=payload
        def raise_for_status(self): pass
        def json(self): return self.payload
    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def post(self,*args,**kwargs): return Response({"elements":[]})
        async def get(self,url,params):
            requests.append((url,params))
            return Response({"features":[{"properties":{"name":"Cafe B","categories":["catering.cafe"],"place_id":"test"}},
                                         {"properties":{"categories":["education.library"]}}]})
    with patch("backend.app.places.httpx.AsyncClient",return_value=Client()):
        result=asyncio.run(find_places("morskaya"))
        assert asyncio.run(find_places("morskaya"))==result
    assert len(requests)==1
    assert requests[0][1]["apiKey"]=="test-key"
    assert result==[{"name":"Cafe B","category":"кафе","source":"Geoapify / OpenStreetMap","osm_id":"test"}]


def test_window_transfer_uses_cached_walking_route_and_fallback(monkeypatch):
    transfer_cache.clear()
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")
    calls=[]
    def route(start, end, mode):
        calls.append((start,end,mode))
        return 35
    monkeypatch.setattr("backend.app.window_routes.route_minutes",route)
    rows=[{"minutes":70,"transfer_minutes":20,"available_minutes":50,"campus_key":"morskaya",
           "next_campus_key":"lensoveta","transfer_source":"rough walking distance"}]
    first=asyncio.run(refine_windows(rows,25))
    second=asyncio.run(refine_windows(rows,40))
    assert len(calls)==1 and calls[0][2]=="walking"
    assert first[0]["transfer_minutes"]==40 and first[0]["available_minutes"]==30
    assert first[0]["transfer_source"]=="Geoapify walk + 5 min reserve"
    # 30 минут при пороге 40 — ниже порога, но магазин рядом влезает → режим shop
    assert len(second)==1 and second[0]["food_mode"]=="shop"
    monkeypatch.delenv("GEOAPIFY_API_KEY")
    fallback=asyncio.run(refine_windows(rows,40))
    # Без Geoapify переезд остаётся 20 мин → доступно 50 > 40 → режим food
    assert fallback[0]["transfer_minutes"]==20 and fallback[0]["food_mode"]=="food"


def test_window_transfer_limits_distinct_pairs_per_plan(monkeypatch):
    transfer_cache.clear()
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")
    calls=[]
    def route(start, end, mode):
        calls.append((start,end))
        return 10
    monkeypatch.setattr("backend.app.window_routes.route_minutes", route)
    pairs=[("morskaya","lensoveta"),("lensoveta","morskaya"),
           ("morskaya","gastello"),("gastello","morskaya")]
    rows=[{"minutes":90,"transfer_minutes":20,"available_minutes":70,
           "campus_key":a,"next_campus_key":b} for a,b in pairs]
    result=asyncio.run(refine_windows(rows,20))
    assert len(result)==4 and len(calls)==3
    assert result[-1]["transfer_minutes"]==20
