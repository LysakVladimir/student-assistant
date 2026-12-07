"""Формат времени в пути и использование сохранённых оценок маршрута (дом -> корпус) в плане и времени выхода."""
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))

from route_service import format_travel_time  # noqa: E402

NOTE = "Ориентировочное время в пути: 1 час. 11 мин. Актуальное время может отличаться."
MONDAY = date(2026, 12, 7)


@pytest.mark.parametrize("minutes, text", [(71, "1 час. 11 мин."), (45, "45 мин."), (120, "2 час."), (60, "1 час."),
                                           (61, "1 час. 1 мин."), (0, "0 мин."), (125, "2 час. 5 мин.")])
def test_format_travel_time(minutes, text):
    assert format_travel_time(minutes) == text


def _bot_db(tmp_path):
    import app_models as m
    engine = create_engine(f"sqlite:///{tmp_path / 'bot.db'}")
    m.Base.metadata.create_all(engine)
    return m, sessionmaker(bind=engine)()


def _bot_user(m, db, address="Невский пр., 1", mode="public_transport", estimate=71, estimate_address=None):
    user = m.User(telegram_id=1, name="T", home_address=address, travel_mode=mode, prep_minutes=20, buffer_minutes=10, travel_minutes=35)
    db.add(user); db.commit()
    db.add(m.Lesson(user_id=user.id, subject="Матан", weekday=0, start_time="13:00", end_time="14:30", room="52-35 (Б. Морская 67)",
                    campus="", week_parity="both", lesson_type="lecture"))
    if estimate:
        db.add(m.EstimatedRoute(user_id=user.id, campus_key="morskaya", minutes=estimate, home_lat=59.9, home_lon=30.3,
                                address=estimate_address or address, travel_mode=mode, provider="Geoapify"))
    db.commit()
    return user


def test_bot_plan_uses_saved_estimate_for_departure(tmp_path):
    from plan import plan_text
    m, db = _bot_db(tmp_path)
    user = _bot_user(m, db)
    text = plan_text(db, user, target_date=MONDAY)
    assert NOTE in text
    assert "🚪 Время выхода: 11:39" in text          # 13:00 - (71 дорога + 10 запас); сборы не учитываются
    assert "Использовано значение по умолчанию" not in text


def test_bot_plan_without_estimate_says_so(tmp_path):
    from plan import plan_text
    m, db = _bot_db(tmp_path)
    user = _bot_user(m, db, estimate=None)
    text = plan_text(db, user, target_date=MONDAY)
    assert "Ориентировочное время в пути" not in text
    assert "не рассчитано" in text and "35 мин." in text
    assert "🚪 Время выхода: 12:15" in text           # 13:00 - (35 по умолчанию + 10 запас)


def test_stale_estimate_after_address_change_is_ignored(tmp_path):
    from plan import plan_text
    m, db = _bot_db(tmp_path)
    user = _bot_user(m, db, address="Новый адрес 5", estimate=71, estimate_address="Старый адрес 1")
    assert "Ориентировочное время в пути" not in plan_text(db, user, target_date=MONDAY)


def _backend_db(tmp_path):
    from backend.app import models as bm
    engine = create_engine(f"sqlite:///{tmp_path / 'backend.db'}")
    bm.Base.metadata.create_all(engine)
    return bm, sessionmaker(bind=engine)()


def _backend_user(bm, db, with_estimate=True):
    user = bm.User(telegram_id=2, name="T", home_address="Невский пр., 1", travel_mode="public_transport",
                   prep_minutes=20, buffer_minutes=10, travel_minutes=35)
    db.add(user); db.commit()
    db.add(bm.Lesson(user_id=user.id, subject="Матан", weekday=0, start_time="13:00", end_time="14:30",
                     room="52-35 (Б. Морская 67)", campus="", week_parity="both", lesson_type="lecture"))
    if with_estimate:
        db.add(bm.EstimatedRoute(user_id=user.id, campus_key="morskaya", minutes=71, home_lat=59.9, home_lon=30.3,
                                 address="Невский пр., 1", travel_mode="public_transport", provider="Geoapify"))
    db.commit()
    return user


def test_backend_plan_and_agent_use_saved_estimate(tmp_path):
    from backend.app.services import build_plan
    from backend.app.agent import _plan_reply
    bm, db = _backend_db(tmp_path)
    user = _backend_user(bm, db)
    plan = build_plan(db, user, MONDAY)
    assert plan["departure_time"] == "11:39" and plan["travel_minutes"] == 71 and plan["travel_estimated"] is True
    assert plan["travel_text"] == NOTE
    assert NOTE in _plan_reply(db, user, "расписание на понедельник")["answer"]
    assert NOTE in _plan_reply(db, user, "во сколько выйти в понедельник")["answer"]


def test_backend_plan_falls_back_without_estimate(tmp_path):
    from backend.app.services import build_plan
    bm, db = _backend_db(tmp_path)
    user = _backend_user(bm, db, with_estimate=False)
    plan = build_plan(db, user, MONDAY)
    assert plan["departure_time"] == "12:15" and plan["travel_estimated"] is False and plan["travel_text"] is None


def test_prep_minutes_never_changes_departure(tmp_path):
    from plan import plan_text
    from backend.app.services import build_plan
    m, db = _bot_db(tmp_path)
    user = _bot_user(m, db)
    user.prep_minutes = 90; db.commit()
    assert "🚪 Время выхода: 11:39" in plan_text(db, user, target_date=MONDAY)
    bm, bdb = _backend_db(tmp_path)
    buser = _backend_user(bm, bdb)
    buser.prep_minutes = 90; bdb.commit()
    assert build_plan(bdb, buser, MONDAY)["departure_time"] == "11:39"


def test_backend_ignores_legacy_estimates(tmp_path):
    from backend.app.services import build_plan
    bm, db = _backend_db(tmp_path)
    user = _backend_user(bm, db)
    db.query(bm.EstimatedRoute).update({"provider": "legacy"}); db.commit()
    plan = build_plan(db, user, MONDAY)
    assert plan["travel_estimated"] is False and plan["travel_minutes"] == 35 and plan["departure_time"] == "12:15"
