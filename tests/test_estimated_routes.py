import os
import subprocess
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

import pytest

from campus_catalog import CAMPUSES, campus_point, resolve_campus
from route_service import RouteUnavailable, estimate_all, geocode_address


def test_catalog_matches_schedule_and_coordinates():
    assert len(CAMPUSES) == 3
    assert campus_point("morskaya") == (59.929560, 30.296671)
    assert campus_point("lensoveta") == (59.855733, 30.330457)
    assert campus_point("gastello") == (59.857477, 30.327744)
    assert resolve_campus("52-35 (Б. Морская 67)") == "morskaya"
    assert resolve_campus("Гастелло, 15") == "gastello"


def test_geocoder_errors_and_coordinates(monkeypatch):
    import route_service
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")
    def reply(url, params, timeout):
        assert url == route_service.GEOCODE_URL
        assert params["apiKey"] == "test-key"
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"results": [{"lat": 59.9, "lon": 30.3}]})
    monkeypatch.setattr(route_service.httpx, "get", reply)
    assert geocode_address("St Petersburg Test Street 1") == (59.9, 30.3)
    with pytest.raises(RouteUnavailable):
        geocode_address("bad")
    monkeypatch.setattr(route_service.httpx, "get", lambda *a, **kw: (_ for _ in ()).throw(TimeoutError()))
    with pytest.raises(RouteUnavailable):
        geocode_address("St Petersburg Test Street 1")


def test_three_estimates_use_same_origin(monkeypatch):
    import route_service
    monkeypatch.setattr(route_service, "geocode_address", lambda address: (59.9, 30.3))
    calls = []
    def route(a, b, mode):
        calls.append((a, b, mode))
        return len(calls) * 10
    monkeypatch.setattr(route_service, "route_minutes", route)
    point, result = estimate_all("Адрес 1", "public_transport")
    assert point == (59.9, 30.3)
    assert set(result) == set(CAMPUSES)
    assert all(a == point and mode == "public_transport" for a, _, mode in calls)


def test_motorized_route_time_is_cut_by_quarter(monkeypatch):
    """Geoapify завышает время в пути; для транспорта и авто результат уменьшаем на 25%."""
    import route_service
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")

    def reply(url, params, timeout):
        # 4260 секунд = 71 минута; с поправкой 71 * 0.75 = 53.25 → 53
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"features": [{"properties": {"time": 4260}}]})

    monkeypatch.setattr(route_service.httpx, "get", reply)
    assert route_service.route_minutes((59.9, 30.3), campus_point("morskaya"), "public_transport") == 53
    assert route_service.route_minutes((59.9, 30.3), campus_point("morskaya"), "personal") == 53
    # пеший маршрут не режем: Geoapify считает его по пешеходной сетке, ожидания там нет
    assert route_service.route_minutes((59.9, 30.3), campus_point("morskaya"), "walking") == 71


def test_short_motorized_route_never_drops_below_one_minute(monkeypatch):
    import route_service
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")
    monkeypatch.setattr(route_service.httpx, "get", lambda *a, **kw: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: {"features": [{"properties": {"time": 60}}]}))
    assert route_service.route_minutes((59.9, 30.3), campus_point("morskaya"), "personal") == 1


def test_coordinate_route_uses_geoapify(monkeypatch):
    import route_service
    monkeypatch.setenv("GEOAPIFY_API_KEY", "test-key")
    calls = []
    def reply(url, params, timeout):
        calls.append((url, params))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"features": [{"properties": {"time": 2701}}]})
    monkeypatch.setattr(route_service.httpx, "get", reply)
    assert route_service.route_minutes((59.9, 30.3), campus_point("morskaya"), "public_transport") == 35
    assert calls[0][1]["mode"] == "transit"
    assert route_service.route_minutes((59.9, 30.3), campus_point("morskaya"), "personal") == 35
    assert calls[1][1]["mode"] == "drive"
    monkeypatch.setattr(route_service.httpx, "get", lambda *a, **kw: (_ for _ in ()).throw(TimeoutError()))
    with pytest.raises(RouteUnavailable):
        route_service.route_minutes((59.9, 30.3), campus_point("morskaya"), "personal")
    with pytest.raises(RouteUnavailable):
        route_service.route_minutes((float("nan"), 30.3), campus_point("morskaya"), "personal")


def test_geoapify_failure_traceback_hides_key_and_coordinates(monkeypatch):
    import httpx
    import route_service
    monkeypatch.setenv("GEOAPIFY_API_KEY", "private-test-key")
    def fail(url, params, timeout):
        request = httpx.Request("GET", url, params=params)
        raise httpx.ConnectError("connection failed", request=request)
    monkeypatch.setattr(route_service.httpx, "get", fail)
    origin = (59.9, 30.3)
    destination = campus_point("morskaya")
    try:
        route_service.route_minutes(origin, destination, "personal")
    except RouteUnavailable as error:
        rendered = "".join(traceback.format_exception(error))
        assert "private-test-key" not in rendered
        assert "59.9" not in rendered
    else:
        raise AssertionError("network failure was accepted")


def test_profile_persistence_and_migration_in_isolated_database(tmp_path):
    database = tmp_path / "study.db"
    script = r'''
from unittest.mock import patch
from sqlalchemy import inspect
from backend.app.db import SessionLocal, engine
from backend.app.migrations import apply_migrations
from backend.app.models import User, EstimatedRoute
from backend.app.main import patch_me, get_estimated_routes
from backend.app.schemas import UserPatch
from fastapi import HTTPException
apply_migrations()
apply_migrations()
assert "estimated_routes" in inspect(engine).get_table_names()
with SessionLocal() as db:
    user = User(telegram_id=777, name="Test", home_address="old")
    db.add(user); db.commit(); db.refresh(user)
    with patch("backend.app.main.estimate_all", return_value=((59.9, 30.3), {"morskaya": 30, "lensoveta": 40, "gastello": 50})) as calc:
        assert patch_me(UserPatch(home_address="Новый адрес, 1"), db, user)["routes_updated"]
        assert not patch_me(UserPatch(home_address="Новый адрес, 1"), db, user)["routes_updated"]
        assert calc.call_count == 1
    assert sorted(x["minutes"] for x in get_estimated_routes(db, user)) == [30, 40, 50]
    with patch("backend.app.main.estimate_all", side_effect=HTTPException(422, "failed")):
        try: patch_me(UserPatch(home_address="Ошибка, 2"), db, user)
        except HTTPException: pass
    db.refresh(user)
    assert user.home_address == "Новый адрес, 1"
    assert sorted(x["minutes"] for x in get_estimated_routes(db, user)) == [30, 40, 50]
'''
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    env.pop("GEOAPIFY_API_KEY", None)
    result = subprocess.run([sys.executable, "-c", script], env=env, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_legacy_estimates_survive_provider_migration(tmp_path):
    import sqlite3
    database = tmp_path / "legacy.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE estimated_routes (id INTEGER PRIMARY KEY, user_id INTEGER, campus_key VARCHAR(40), minutes INTEGER, home_lat FLOAT, home_lon FLOAT, address VARCHAR(255), travel_mode VARCHAR(30), calculated_at DATETIME)")
        connection.execute("INSERT INTO estimated_routes (id,user_id,campus_key,minutes,home_lat,home_lon,address,travel_mode) VALUES (1,1,'morskaya',42,59.9,30.3,'old','personal')")
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    script = "from backend.app.main import app; from backend.app.db import engine; from sqlalchemy import text; c=engine.connect(); r=c.execute(text('SELECT minutes,provider FROM estimated_routes WHERE id=1')).one(); assert r==(42,'legacy')"
    result = subprocess.run([sys.executable, "-c", script], env=env, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
