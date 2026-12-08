"""Сохранение настроек не блокируется ошибкой маршрута; адрес с латиницей; город берётся до первой запятой."""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app import migrations

# main.py применяет миграции боевой БД при импорте; в тесте отключаем и сразу возвращаем как было.
_original_apply = migrations.apply_migrations
migrations.apply_migrations = lambda: None
from backend.app import main, services as svc  # noqa: E402
migrations.apply_migrations = _original_apply
from backend.app.address import extract_city  # noqa: E402
from backend.app.db import Base  # noqa: E402
from backend.app.models import EstimatedRoute, User  # noqa: E402
from backend.app.schemas import UserPatch  # noqa: E402
from route_service import RouteUnavailable  # noqa: E402

HEADERS = {"X-Dev-Telegram-Id": "555"}
ESTIMATES = ((59.9, 30.3), {"morskaya": 30, "lensoveta": 40, "gastello": 50})


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as session:
        user = User(telegram_id=1, name="Test", home_address="")
        session.add(user); session.commit(); session.refresh(user)
        yield session, user, Session


# ---------- 1. ошибка маршрута не блокирует сохранение ----------

def test_failed_route_does_not_block_other_settings(db):
    session, user, _ = db
    with patch("backend.app.main.estimate_all", side_effect=RouteUnavailable("Geoapify service is unavailable")):
        result = main.patch_me(UserPatch(home_address="Санкт-Петербург, ул. Типанова, д. 5А",
                                         first_notification_time="06:30", prep_minutes=25), session, user)
    session.refresh(user)
    assert (user.first_notification_time, user.prep_minutes) == ("06:30", 25)
    assert user.home_address == "Санкт-Петербург, ул. Типанова, д. 5А"
    assert result["routes_updated"] is False and result["routes_error"] == "сервис маршрутов временно недоступен"
    assert session.query(EstimatedRoute).count() == 0


def test_route_calculation_is_retried_on_next_save_and_not_repeated_when_fresh(db):
    session, user, _ = db
    payload = dict(home_address="Санкт-Петербург, ул. Типанова, д. 5А")
    with patch("backend.app.main.estimate_all", side_effect=RouteUnavailable("Address was not recognized by Geoapify")):
        assert main.patch_me(UserPatch(**payload), session, user)["routes_error"].startswith("адрес не распознан")
    with patch("backend.app.main.estimate_all", return_value=ESTIMATES) as calc:
        first = main.patch_me(UserPatch(**payload), session, user)   # тот же адрес: пересчёт повторяется
        second = main.patch_me(UserPatch(**payload), session, user)  # расчёт актуален: Geoapify не трогаем
    assert first["routes_updated"] and first["routes_error"] is None
    assert second["routes_updated"] is False and calc.call_count == 1
    assert sorted(r.minutes for r in session.query(EstimatedRoute).all()) == [30, 40, 50]


def test_old_estimates_are_not_used_after_failed_recalculation(db):
    session, user, _ = db
    with patch("backend.app.main.estimate_all", return_value=ESTIMATES):
        main.patch_me(UserPatch(home_address="Санкт-Петербург, ул. Первая, 1"), session, user)
    with patch("backend.app.main.estimate_all", side_effect=RouteUnavailable("Geoapify service is unavailable")):
        main.patch_me(UserPatch(home_address="Санкт-Петербург, ул. Вторая, 2"), session, user)
    session.refresh(user)
    rows = session.query(EstimatedRoute).all()
    assert all(r.address != user.home_address for r in rows)  # расчёты относятся к старому адресу и планом не используются


def test_api_patch_returns_200_when_route_fails(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    def override_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(main.settings, "dev_auth", True)
    main.app.dependency_overrides[main.get_db] = override_db
    try:
        with TestClient(main.app) as client:
            client.get("/api/me", headers=HEADERS)
            with patch("backend.app.main.estimate_all", side_effect=RouteUnavailable("Geoapify has no public transport route for these coordinates")):
                r = client.patch("/api/me", headers=HEADERS, json={"home_address": "Санкт-Петербург, ул. Типанова, д. 5A",
                                                                     "first_notification_time": "06:45"})
            assert r.status_code == 200
            assert "маршрута" in r.json()["routes_error"]
            me = client.get("/api/me", headers=HEADERS).json()
            assert me["first_notification_time"] == "06:45" and me["home_address"].endswith("5A")
    finally:
        main.app.dependency_overrides.clear()


# ---------- 2. латинская литера в номере дома ----------

@pytest.mark.parametrize("address", [
    "Санкт-Петербург, ул. Типанова, д. 5A",
    "Санкт-Петербург, пр. Ветеранов, 10 к2 лит. B",
    "Санкт-Петербург, ул. Типанова, д. 5А",
    "Санкт-Петербург",
    "",
])
def test_latin_letters_allowed_outside_city(address):
    assert UserPatch(home_address=address).home_address == address


@pytest.mark.parametrize("address", ["Moscow", "Saint Petersburg, ул. Типанова, 5", "г. Spb, Невский пр., 1"])
def test_latin_city_is_rejected_with_clear_message(address):
    with pytest.raises(ValidationError, match="до первой запятой"):
        UserPatch(home_address=address)


# ---------- 3. город берётся из адреса до первой запятой ----------

@pytest.mark.parametrize("address, city", [
    ("Санкт-Петербург, ул. Типанова, д. 5А", "Санкт-Петербург"),
    ("  Москва ,Тверская, 1", "Москва"),
    ("г. Санкт-Петербург, Невский пр., 1", "Санкт-Петербург"),
    ("г.Казань, ул. Баумана, 2", "Казань"),
    ("город Омск, ул. Ленина, 3", "Омск"),
    ("Гатчина, Красная ул., 4", "Гатчина"),  # «Г» в начале названия не принимается за «г.»
    ("Санкт-Петербург", "Санкт-Петербург"),
    ("", ""), (None, ""), (", ул. Без города", ""),
])
def test_extract_city(address, city):
    assert extract_city(address) == city


def test_weather_searches_by_city_only(monkeypatch):
    captured = {}

    class Resp:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, params=None):
            if "geocoding" in url:
                captured["name"] = params["name"]
                return Resp({"results": []})
            raise AssertionError("прогноз не должен запрашиваться, если город не найден")

    monkeypatch.setattr(svc.httpx, "AsyncClient", FakeClient)
    user = SimpleNamespace(home_address="Санкт-Петербург, ул. Типанова, д. 5А", timezone="Europe/Moscow")
    result = asyncio.run(svc.get_weather_forecast(user))
    assert captured["name"] == "Санкт-Петербург"          # а не весь адрес
    assert "до первой запятой" in result["message"]       # подсказка, как исправить адрес

    no_city = asyncio.run(svc.get_weather_forecast(SimpleNamespace(home_address=", ул. Без города", timezone="Europe/Moscow")))
    assert no_city["available"] is False and "город первым" in no_city["message"]
