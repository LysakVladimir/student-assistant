"""Каталог точек питания у корпусов ГУАП и его подключение к окнам."""
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app import migrations

_original_apply = migrations.apply_migrations
migrations.apply_migrations = lambda: None
from backend.app import main  # noqa: E402
from backend.app.db import Base  # noqa: E402
from backend.app.services import find_windows  # noqa: E402
from campus_catalog import CAMPUSES  # noqa: E402
from food_places import FOOD_PLACES, eat_trip_minutes, food_for_campus  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"X-Dev-Telegram-Id": "888"}


def test_every_campus_has_three_or_four_places():
    assert set(FOOD_PLACES) == set(CAMPUSES)
    for campus, places in FOOD_PLACES.items():
        assert 3 <= len(places) <= 4, campus
        names = [p["name"] for p in places]
        assert len(names) == len(set(names)), f"дубли в {campus}"


def test_places_have_required_fields_and_are_within_ten_minutes():
    for campus, places in FOOD_PLACES.items():
        for place in places:
            assert place["name"] and place["kind"] and place["address"] and place["hours"]
            assert 1 <= place["walk_minutes"] <= 10, f"{campus}/{place['name']}: не «рядом»"
        # порядок — от ближайшего к дальнему
        assert [p["walk_minutes"] for p in places] == sorted(p["walk_minutes"] for p in places)


def test_food_for_campus_filters_by_available_window():
    # Цикл = ходьба туда-обратно + 15 минут на перекус: 1 мин → 17, 4 мин → 23
    assert [p["trip_minutes"] for p in food_for_campus("lensoveta")] == [17, 23, 23, 23]

    only_nearest = food_for_campus("lensoveta", 17)
    assert [p["name"] for p in only_nearest] == ["Чисто по-Питерски"]
    assert only_nearest[0]["trip_minutes"] == 17

    assert food_for_campus("lensoveta", 22)[0]["name"] == "Чисто по-Питерски"
    assert len(food_for_campus("lensoveta", 23)) == 4      # 23 уже влезает
    assert food_for_campus("lensoveta", 16) == []          # меньше ближайшего

    everything = food_for_campus("lensoveta")
    assert len(everything) == len(FOOD_PLACES["lensoveta"])
    assert all("trip_minutes" in p for p in everything)


def test_food_for_campus_handles_unknown_or_missing_campus():
    assert food_for_campus(None) == []
    assert food_for_campus("") == []
    assert food_for_campus("нет-такого") == []


def test_eat_trip_is_walk_both_ways_plus_meal():
    assert eat_trip_minutes({"walk_minutes": 4}) == 23      # 4*2 + 15
    assert eat_trip_minutes({"walk_minutes": 4}, meal_minutes=20) == 28


def test_windows_attach_food_for_the_campus_student_is_in():
    # Окно в корпусе на Ленсовета, 14 — еда должна быть оттуда, а не от Гастелло
    a = SimpleNamespace(end_time="10:00", room="Ленсовета 14", campus="")
    b = SimpleNamespace(start_time="12:00", room="Ленсовета 14", campus="")
    window = find_windows([a, b], threshold=40)[0]
    assert window["campus_key"] == "lensoveta"
    names = [p["name"] for p in window["food"]]
    assert "Чисто по-Питерски" in names
    assert all(p["walk_minutes"] <= 10 for p in window["food"])


def test_short_window_offers_no_place():
    # У Гастелло ближайшая точка в 3 минутах: 3*2 + 15 = 21 минута на весь цикл.
    a = SimpleNamespace(end_time="10:00", room="Гастелло 15", campus="")
    b = SimpleNamespace(start_time="10:20", room="Гастелло 15", campus="")
    window = find_windows([a, b], threshold=20)[0]
    assert window["minutes"] == 20
    assert window["food"] == []          # 20 минут не хватает даже на ближайшую

    # А 21 минуты уже хватает: первая — ближайшая, все укладываются в цикл
    b2 = SimpleNamespace(start_time="10:21", room="Гастелло 15", campus="")
    longer = find_windows([a, b2], threshold=20)[0]
    assert longer["food"][0]["name"] == "Белые ночи"
    assert longer["food"][0]["trip_minutes"] == 21
    assert all(p["trip_minutes"] <= 21 for p in longer["food"])
    assert [p["walk_minutes"] for p in longer["food"]] == sorted(p["walk_minutes"] for p in longer["food"])


def test_window_without_campus_has_no_food():
    a = SimpleNamespace(end_time="10:00", room="", campus="")
    b = SimpleNamespace(start_time="12:00", room="", campus="")
    window = find_windows([a, b], threshold=40)[0]
    assert window["food"] == []


def test_food_endpoint_lists_all_campuses():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    def override_db():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    main.app.dependency_overrides[main.get_db] = override_db
    try:
        with TestClient(main.app) as client:
            everything = client.get("/api/food").json()
            assert set(everything) == set(CAMPUSES)
            assert all(len(v) >= 3 for v in everything.values())

            single = client.get("/api/food", params={"campus_key": "gastello"}).json()
            assert list(single) == ["gastello"]
            assert single["gastello"][0]["name"] == "Белые ночи"

            filtered = client.get("/api/food", params={"campus_key": "lensoveta", "available_minutes": 17}).json()
            assert [p["name"] for p in filtered["lensoveta"]] == ["Чисто по-Питерски"]

            assert client.get("/api/food", params={"campus_key": "unknown"}).status_code == 404
    finally:
        main.app.dependency_overrides.clear()


def test_bot_plan_mentions_food_in_window():
    """Бот подставляет точки питания в текст плана (через общий каталог)."""
    sys.path.insert(0, str(ROOT / "bot"))
    from plan import plan_text

    class Query:
        def __init__(self, rows): self.rows = rows
        def filter_by(self, **kwargs): return self
        def order_by(self, *args): return self
        def all(self): return self.rows

    lessons = [SimpleNamespace(start_time="10:00", end_time="11:30", subject="Физика", lesson_type="lecture",
                               room="Ленсовета 14", campus="", week_parity="both", teacher=""),
               SimpleNamespace(start_time="13:00", end_time="14:30", subject="Химия", lesson_type="lecture",
                               room="Ленсовета 14", campus="", week_parity="both", teacher="")]
    user = SimpleNamespace(id=1, min_window_minutes=40, travel_minutes=30, buffer_minutes=10, prep_minutes=20,
                           home_address="", travel_mode="public_transport")

    class DB:
        def query(self, model):
            from app_models import Lesson
            return Query(lessons if model is Lesson else [])

    text = plan_text(DB(), user, target_date=__import__("datetime").date(2026, 12, 14), include_departure=False)
    assert "Где поесть" in text
    assert "Чисто по-Питерски" in text
