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
from food_places import (  # noqa: E402
    FOOD_PLACES, SHOPS, eat_trip_minutes, food_for_campus, shop_trip_minutes,
    shops_for_campus, window_food_options,
)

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


def test_every_campus_has_two_or_three_shops():
    assert set(SHOPS) == set(CAMPUSES)
    for campus, shops in SHOPS.items():
        assert 2 <= len(shops) <= 3, campus
        names = [s["name"] for s in shops]
        assert len(names) == len(set(names)), f"дубли магазинов в {campus}"
        for shop in shops:
            assert shop["name"] and shop["kind"] and shop["address"] and shop["hours"]
            assert 1 <= shop["walk_minutes"] <= 10
        assert [s["walk_minutes"] for s in shops] == sorted(s["walk_minutes"] for s in shops)


def test_shops_for_campus_filters_by_available_window():
    # Цикл магазина = ходьба туда-обратно + 10 минут: 2 мин → 14, 4 мин → 18
    assert [s["trip_minutes"] for s in shops_for_campus("lensoveta")] == [14, 14, 18]
    assert [s["name"] for s in shops_for_campus("lensoveta", 14)] == ["Булочная", "Ермолино"]
    assert len(shops_for_campus("lensoveta", 18)) == 3
    assert shops_for_campus("lensoveta", 13) == []
    assert shops_for_campus(None) == []


def test_shop_trip_is_walk_both_ways_plus_shop_minutes():
    assert shop_trip_minutes({"walk_minutes": 3}) == 16      # 3*2 + 10


def test_window_food_options_switches_mode_at_threshold():
    # > 40 минут — заведения
    long = window_food_options("lensoveta", 60)
    assert long["mode"] == "food"
    assert long["places"][0]["name"] == "Чисто по-Питерски"
    assert long["shops"] == []

    # ровно 40 (граничное окно) — и заведения, и магазины
    at40 = window_food_options("lensoveta", 40)
    assert at40["mode"] == "both"
    assert at40["places"][0]["name"] == "Чисто по-Питерски"
    assert all(p["kind"] in {"пекарня", "магазин", "супермаркет"} for p in at40["shops"])
    assert len(at40["shops"]) >= 2

    # меньше порога — только магазины
    below = window_food_options("lensoveta", 30, threshold=40)
    assert below["mode"] == "shop"
    assert below["places"] == below["shops"]
    assert all(p["kind"] in {"пекарня", "магазин", "супермаркет"} for p in below["places"])

    # свой порог: окно == порогу -> both, чуть меньше -> shop
    assert window_food_options("lensoveta", 30, threshold=30)["mode"] == "both"
    assert window_food_options("lensoveta", 29, threshold=30)["mode"] == "shop"

    # короткое окно 15 минут: у Ленсовета магазин в 2 минутах (14 мин цикла) влезает
    short = window_food_options("lensoveta", 15)
    assert short["mode"] == "shop"
    assert short["places"][0]["name"] == "Булочная"

    # слишком короткое окно — ничего
    assert window_food_options("lensoveta", 5) == {"mode": None, "places": [], "shops": []}
    assert window_food_options(None, 60) == {"mode": None, "places": [], "shops": []}


def test_eat_trip_is_walk_both_ways_plus_meal():
    assert eat_trip_minutes({"walk_minutes": 4}) == 23      # 4*2 + 15
    assert eat_trip_minutes({"walk_minutes": 4}, meal_minutes=20) == 28


def test_windows_attach_food_for_the_campus_student_is_in():
    # Окно 120 минут (>40) — заведения у корпуса, где студент в окне
    a = SimpleNamespace(end_time="10:00", room="Ленсовета 14", campus="")
    b = SimpleNamespace(start_time="12:00", room="Ленсовета 14", campus="")
    window = find_windows([a, b], threshold=40)[0]
    assert window["campus_key"] == "lensoveta"
    assert window["food_mode"] == "food"
    names = [p["name"] for p in window["food"]]
    assert "Чисто по-Питерски" in names
    assert all(p["walk_minutes"] <= 10 for p in window["food"])


def test_short_window_offers_shop_not_restaurant():
    # Окно меньше порога: только магазины, без заведений.
    options = window_food_options("gastello", 30, threshold=40)
    assert options["mode"] == "shop"
    assert options["places"][0]["name"] == "Белорусский дворик"
    assert all(p["trip_minutes"] <= 30 for p in options["places"])
    assert all(p["kind"] in {"магазин", "пекарня", "супермаркет"} for p in options["places"])

    # Граничное окно (== порогу): и заведения, и магазины
    a = SimpleNamespace(end_time="10:00", room="Гастелло 15", campus="")
    b = SimpleNamespace(start_time="10:30", room="Гастелло 15", campus="")
    at30 = find_windows([a, b], threshold=30)[0]
    assert at30["food_mode"] == "both"
    assert at30["food"][0]["name"] == "Белые ночи"
    assert at30["shops"][0]["name"] == "Белорусский дворик"

    # Окно больше порога — заведения
    b3 = SimpleNamespace(start_time="10:41", room="Гастелло 15", campus="")
    over40 = find_windows([a, b3], threshold=40)[0]
    assert over40["food_mode"] == "food"
    assert over40["food"][0]["name"] == "Белые ночи"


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

            filtered = client.get("/api/food", params={"campus_key": "lensoveta", "available_minutes": 30}).json()
            assert filtered["lensoveta"]["mode"] == "shop"
            assert filtered["lensoveta"]["places"][0]["name"] == "Булочная"

            long_window = client.get("/api/food", params={"campus_key": "lensoveta", "available_minutes": 60}).json()
            assert long_window["lensoveta"]["mode"] == "food"
            assert "Чисто по-Питерски" in [p["name"] for p in long_window["lensoveta"]["places"]]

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


def test_bot_plan_offers_shops_for_short_window():
    """Короткое окно (≤40 мин) — бот предлагает магазин, а не заведение."""
    sys.path.insert(0, str(ROOT / "bot"))
    from plan import plan_text

    class Query:
        def __init__(self, rows): self.rows = rows
        def filter_by(self, **kwargs): return self
        def order_by(self, *args): return self
        def all(self): return self.rows

    lessons = [SimpleNamespace(start_time="10:00", end_time="11:30", subject="Физика", lesson_type="lecture",
                               room="Ленсовета 14", campus="", week_parity="both", teacher=""),
               SimpleNamespace(start_time="12:00", end_time="13:30", subject="Химия", lesson_type="lecture",
                               room="Ленсовета 14", campus="", week_parity="both", teacher="")]
    user = SimpleNamespace(id=1, min_window_minutes=40, travel_minutes=30, buffer_minutes=10, prep_minutes=20,
                           home_address="", travel_mode="public_transport")

    class DB:
        def query(self, model):
            from app_models import Lesson
            return Query(lessons if model is Lesson else [])

    text = plan_text(DB(), user, target_date=__import__("datetime").date(2026, 12, 14), include_departure=False)
    assert "Магазины рядом" in text
    assert "Булочная" in text
    assert "Где поесть" not in text


def test_bot_plan_offers_both_at_boundary_window():
    """Граничное окно (== порогу) — бот предлагает и заведения, и магазины."""
    sys.path.insert(0, str(ROOT / "bot"))
    from plan import plan_text

    class Query:
        def __init__(self, rows): self.rows = rows
        def filter_by(self, **kwargs): return self
        def order_by(self, *args): return self
        def all(self): return self.rows

    lessons = [SimpleNamespace(start_time="10:00", end_time="11:30", subject="Физика", lesson_type="lecture",
                               room="Ленсовета 14", campus="", week_parity="both", teacher=""),
               SimpleNamespace(start_time="12:10", end_time="13:40", subject="Химия", lesson_type="lecture",
                               room="Ленсовета 14", campus="", week_parity="both", teacher="")]
    user = SimpleNamespace(id=1, min_window_minutes=40, travel_minutes=30, buffer_minutes=10, prep_minutes=20,
                           home_address="", travel_mode="public_transport")

    class DB:
        def query(self, model):
            from app_models import Lesson
            return Query(lessons if model is Lesson else [])

    text = plan_text(DB(), user, target_date=__import__("datetime").date(2026, 12, 14), include_departure=False)
    assert "Времени не так уж и много" in text
    assert "можно сходить покушать" in text
    assert "магазин за перекусом" in text
    # Граничное окно — одна ситуация «покушать или магазин», без отдельного блока магазинов.
    assert "Магазины рядом" not in text
    assert text.count("Времени не так уж и много") == 1


def test_bot_plan_shows_food_only_for_largest_window():
    """Еда/магазины предлагаются только для одного — самого большого окна."""
    sys.path.insert(0, str(ROOT / "bot"))
    from plan import plan_text

    class Query:
        def __init__(self, rows): self.rows = rows
        def filter_by(self, **kwargs): return self
        def order_by(self, *args): return self
        def all(self): return self.rows

    lessons = [
        SimpleNamespace(start_time="09:00", end_time="10:00", subject="Физика", lesson_type="lecture",
                        room="Ленсовета 14", campus="", week_parity="both", teacher=""),
        SimpleNamespace(start_time="10:30", end_time="11:30", subject="Химия", lesson_type="lecture",
                        room="Ленсовета 14", campus="", week_parity="both", teacher=""),
        SimpleNamespace(start_time="13:00", end_time="14:00", subject="Математика", lesson_type="lecture",
                        room="Ленсовета 14", campus="", week_parity="both", teacher=""),
    ]
    user = SimpleNamespace(id=1, min_window_minutes=40, travel_minutes=30, buffer_minutes=10, prep_minutes=20,
                           home_address="", travel_mode="public_transport")

    class DB:
        def query(self, model):
            from app_models import Lesson
            return Query(lessons if model is Lesson else [])

    text = plan_text(DB(), user, target_date=__import__("datetime").date(2026, 12, 14), include_departure=False)
    windows_text = text.split("🪟 Окна:", 1)[1]
    assert "10:00–10:30 (30 мин.)" in windows_text
    assert "11:30–13:00 (90 мин.)" in windows_text
    # Подсказка о еде — только у самого большого окна.
    assert windows_text.count("Где поесть") == 1
    assert windows_text.count("Магазины рядом") == 0
    short_block = windows_text.split("10:00–10:30 (30 мин.)", 1)[1].split("• 11:30", 1)[0]
    assert "Где поесть" not in short_block and "Магазины рядом" not in short_block
    long_block = windows_text.split("11:30–13:00 (90 мин.)", 1)[1]
    assert "Где поесть" in long_block
