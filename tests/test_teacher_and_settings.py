"""Регрессии доработки: преподаватель в занятии, погода в /today, настройки из чата."""
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app import migrations

_original_apply = migrations.apply_migrations
migrations.apply_migrations = lambda: None
from backend.app import main  # noqa: E402
from backend.app.db import Base  # noqa: E402
from backend.app.models import Lesson, User  # noqa: E402
from backend.app.schemas import LessonIn  # noqa: E402
from backend.app.services import parse_schedule_html, save_guap_schedule  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"X-Dev-Telegram-Id": "777"}
INTERNAL = {"X-Internal-Token": "test-internal-secret"}


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    def override_db():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    monkeypatch.setattr(main.settings, "dev_auth", True)
    monkeypatch.setattr(main.settings, "internal_api_token", "test-internal-secret")
    main.app.dependency_overrides[main.get_db] = override_db
    try:
        with TestClient(main.app) as test_client:
            yield test_client, Session
    finally:
        main.app.dependency_overrides.clear()


# ---------- 1. преподаватель ----------

GUAP_HTML = '''<div class="container content mb-5">
  <h4 class="text-danger">Понедельник</h4>
  <div class="mt-3 text-danger">1 пара (09:30—11:00)</div>
  <div class="mb-3 py-2 d-flex">
    <div>
      <div class="fs-6 lh-sm opacity-50">ЛК</div>
      <div class="lead lh-sm">Физика</div>
      <div class="opacity-75"><a href="?ad=1">Б.Морская, 67 – 11-11</a>
        <a href="?ch=1">Кафедра физики</a>
        <a href="?pr=39410">Турнецкая Е.Л., доцент</a>
        <a href="?gr=1">7103</a></div>
    </div>
  </div>
</div>'''


def test_parser_extracts_teacher_into_its_own_field():
    schedule = parse_schedule_html(GUAP_HTML, "7103")
    lesson = schedule["Понедельник"][0]
    assert lesson["teacher"] == "Турнецкая Е.Л., доцент"


def test_save_guap_schedule_stores_teacher_column_not_notes(client):
    _, Session = client
    with Session() as db:
        user = User(telegram_id=900, name="T")
        db.add(user); db.commit(); db.refresh(user)
        with patch("backend.app.services.get_guap_schedule_by_name", return_value=parse_schedule_html(GUAP_HTML, "7103")):
            saved = save_guap_schedule(db, user, "7103")
        row = db.query(Lesson).first()
        assert row.teacher == "Турнецкая Е.Л., доцент"
        assert "преподаватель" not in row.notes.lower()      # больше не дублируется в заметках
        assert saved[0]["teacher"] == "Турнецкая Е.Л., доцент"


def test_lesson_api_round_trips_teacher(client):
    http, _ = client
    payload = {"subject": "Физика", "lesson_type": "lecture", "weekday": 0, "start_time": "09:30",
               "end_time": "11:00", "room": "11-11", "campus": "Б.Морская", "teacher": "Турнецкая Е.Л.",
               "week_parity": "both", "notes": ""}
    created = http.post("/api/lessons", headers=HEADERS, json=payload)
    assert created.status_code == 200
    lesson_id = created.json()["id"]

    listed = http.get("/api/lessons", headers=HEADERS).json()
    assert listed[0]["teacher"] == "Турнецкая Е.Л."

    payload["teacher"] = "Пойманова Е.Д."
    assert http.put(f"/api/lessons/{lesson_id}", headers=HEADERS, json=payload).status_code == 200
    assert http.get("/api/lessons", headers=HEADERS).json()[0]["teacher"] == "Пойманова Е.Д."


def test_plan_exposes_teacher(client):
    http, _ = client
    from datetime import date
    today_weekday = date.today().weekday()
    http.post("/api/lessons", headers=HEADERS, json={
        "subject": "Физика", "lesson_type": "lecture", "weekday": today_weekday, "start_time": "09:30",
        "end_time": "11:00", "teacher": "Турнецкая Е.Л.", "week_parity": "both"})
    plan = http.get("/api/plan", headers=HEADERS).json()
    assert plan["lessons"][0]["teacher"] == "Турнецкая Е.Л."


def test_teacher_is_optional_and_bounded():
    assert LessonIn(subject="X", weekday=0, start_time="09:00", end_time="10:00").teacher == ""
    with pytest.raises(Exception):
        LessonIn(subject="X", weekday=0, start_time="09:00", end_time="10:00", teacher="т" * 181)


# ---------- 2. настройки из чата ----------

def test_internal_settings_requires_token(client):
    http, _ = client
    assert http.post("/internal/study/settings", json={"telegram_id": 777}).status_code == 401
    assert http.post("/internal/study/settings", json={"telegram_id": 777},
                     headers={"X-Internal-Token": "wrong"}).status_code == 401


def test_internal_settings_reads_current_values(client):
    http, _ = client
    http.get("/api/me", headers=HEADERS)                     # создаёт профиль
    response = http.post("/internal/study/settings", headers=INTERNAL, json={"telegram_id": 777})
    assert response.status_code == 200
    settings = response.json()["settings"]
    assert settings["first_notification_time"] == "07:00"
    assert settings["travel_mode"] == "public_transport"
    assert settings["min_window_minutes"] == 40


def test_internal_settings_change_is_visible_in_mini_app(client):
    http, _ = client
    http.get("/api/me", headers=HEADERS)
    response = http.post("/internal/study/settings", headers=INTERNAL,
                         json={"telegram_id": 777, "changes": {"prep_minutes": 25,
                                                               "first_notification_time": "07:30",
                                                               "travel_mode": "walking"}})
    assert response.status_code == 200
    assert response.json()["settings"]["prep_minutes"] == 25
    me = http.get("/api/me", headers=HEADERS).json()
    assert (me["prep_minutes"], me["first_notification_time"], me["travel_mode"]) == (25, "07:30", "walking")


def test_internal_settings_rejects_unknown_field_and_bad_value(client):
    http, _ = client
    http.get("/api/me", headers=HEADERS)
    assert http.post("/internal/study/settings", headers=INTERNAL,
                     json={"telegram_id": 777, "changes": {"secret": 1}}).status_code == 400
    bad_time = http.post("/internal/study/settings", headers=INTERNAL,
                         json={"telegram_id": 777, "changes": {"first_notification_time": "25:00"}})
    assert bad_time.status_code == 422 and "ЧЧ:ММ" in bad_time.json()["detail"]
    assert http.post("/internal/study/settings", headers=INTERNAL,
                     json={"telegram_id": 777, "changes": {"prep_minutes": 999}}).status_code == 422


def test_internal_settings_unknown_user_is_404(client):
    http, _ = client
    assert http.post("/internal/study/settings", headers=INTERNAL, json={"telegram_id": 123456}).status_code == 404


# ---------- 3. разбор команд /settings ----------

def test_parse_setting_accepts_human_keys():
    sys.path.insert(0, str(ROOT / "bot"))
    from settings_parse import parse_setting

    assert parse_setting("сборы", "25") == ("prep_minutes", 25)
    assert parse_setting("утро", "7:30") == ("first_notification_time", "07:30")
    assert parse_setting("транспорт", "пешком") == ("travel_mode", "walking")
    assert parse_setting("транспорт", "авто") == ("travel_mode", "personal")
    assert parse_setting("адрес", "Санкт-Петербург, ул. Типанова, 5А") == ("home_address", "Санкт-Петербург, ул. Типанова, 5А")
    with pytest.raises(ValueError, match="Неизвестное поле"):
        parse_setting("нечто", "1")
    with pytest.raises(ValueError, match="ЧЧ:ММ"):
        parse_setting("вечер", "20-00")
    with pytest.raises(ValueError, match="целое число"):
        parse_setting("запас", "много")


def test_settings_text_shows_every_editable_field():
    sys.path.insert(0, str(ROOT / "bot"))
    from settings_parse import settings_text

    text = settings_text({"home_address": "Санкт-Петербург, ул. Типанова, 5А", "travel_mode": "walking",
                          "travel_minutes": 35, "prep_minutes": 25, "buffer_minutes": 10,
                          "weather_buffer_minutes": 10, "first_notification_time": "07:30",
                          "evening_reminder_time": "20:00", "min_window_minutes": 40})
    for expected in ("Санкт-Петербург", "пешком", "25 мин.", "07:30", "20:00", "40 мин.", "/settings сборы 25"):
        assert expected in text


# ---------- 4. погода в /today ----------

def test_weather_line_formats_forecast_and_tolerates_missing(monkeypatch):
    sys.path.insert(0, str(ROOT / "bot"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:TEST")   # bot/main.py падает без токена при импорте
    from main import _weather_line

    line = _weather_line({"available": True, "current": {"label": "Дождь", "temperature": 4.4},
                          "advice": ["Возьмите зонт или дождевик", "Прохладно: нужна куртка"]})
    assert "Дождь" in line and "4 °C" in line and "зонт" in line
    assert _weather_line({"available": False}) is None
    assert _weather_line(None) is None
    assert _weather_line({"available": True, "current": {"temperature": None}}) is not None


def test_migration_adds_teacher_column_and_keeps_old_rows(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "old.db").as_posix()
    env["PYTHONPATH"] = str(ROOT)
    code = '''
from sqlalchemy import create_engine,inspect,text
from backend.app.config import settings
engine=create_engine(settings.database_url)
with engine.begin() as c:
    c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, telegram_id BIGINT, home_address VARCHAR(255), travel_mode VARCHAR(30))"))
    c.execute(text("CREATE TABLE lessons (id INTEGER PRIMARY KEY, user_id INTEGER, subject VARCHAR(180), weekday INTEGER, start_time VARCHAR(5), end_time VARCHAR(5))"))
    c.execute(text("INSERT INTO lessons (id,user_id,subject,weekday,start_time,end_time) VALUES (1,1,'Old lesson',0,'09:00','10:00')"))
from backend.app.migrations import apply_migrations
apply_migrations()
apply_migrations()
with engine.connect() as c:
    assert c.execute(text("SELECT subject FROM lessons WHERE id=1")).scalar()=="Old lesson", 'old lesson kept'
    assert c.execute(text("SELECT teacher FROM lessons WHERE id=1")).scalar()=="", 'teacher default'
    assert 'teacher' in {x['name'] for x in inspect(engine).get_columns('lessons')}, 'column added'
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_bot_adds_teacher_column_on_existing_database(tmp_path):
    """create_all не добавляет колонки: без ensure_schema старый файл БД уронил бы бота."""
    database = tmp_path / "bot_old.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    env["TELEGRAM_BOT_TOKEN"] = "123456:TEST"
    env["PYTHONPATH"] = str(ROOT)
    code = '''
from sqlalchemy import create_engine, inspect, text
import main
engine = create_engine(main.DATABASE_URL)
with engine.begin() as c:
    c.execute(text("CREATE TABLE lessons (id INTEGER PRIMARY KEY, user_id INTEGER, subject VARCHAR(180), weekday INTEGER, start_time VARCHAR(5), end_time VARCHAR(5))"))
    c.execute(text("INSERT INTO lessons (id,user_id,subject,weekday,start_time,end_time) VALUES (1,1,'Old lesson',0,'09:00','10:00')"))
main.ensure_schema()
main.ensure_schema()
with engine.connect() as c:
    assert c.execute(text("SELECT teacher FROM lessons WHERE id=1")).scalar() == "", "teacher default"
    assert c.execute(text("SELECT subject FROM lessons WHERE id=1")).scalar() == "Old lesson", "row kept"
    assert "teacher" in {x["name"] for x in inspect(engine).get_columns("lessons")}, "column added"
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT / "bot", capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
