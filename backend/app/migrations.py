"""Non-destructive, versioned schema bootstrap for this compact project.

Only additive migrations are allowed here. Existing tables/data are never dropped.
"""
import logging
from sqlalchemy import inspect, text

from .db import Base, engine
from . import models  # register every mapped table before create_all

SCHEMA_VERSION = "2026_12_15_lesson_location_split_v11"
logger = logging.getLogger(__name__)


def _ensure_route_uniqueness() -> None:
    inspector = inspect(engine)
    named = {item["name"] for item in inspector.get_indexes("estimated_routes")}
    named.update(item["name"] for item in inspector.get_unique_constraints("estimated_routes"))
    if "uq_estimated_route_user_campus" in named:
        return
    with engine.begin() as connection:
        duplicate = connection.execute(text("SELECT user_id, campus_key FROM estimated_routes GROUP BY user_id, campus_key HAVING COUNT(*) > 1 LIMIT 1")).first()
        if duplicate:
            logger.warning("Cannot add estimated_routes unique index: duplicate user/campus rows exist; no data was changed")
            return
        connection.execute(text("CREATE UNIQUE INDEX uq_estimated_route_user_campus ON estimated_routes (user_id, campus_key)"))


def _ensure_user_settings_columns() -> None:
    """Добавляет users.first_notification_time в уже существующую БД (create_all колонки не добавляет)."""
    columns = {c["name"] for c in inspect(engine).get_columns("users")}
    with engine.begin() as connection:
        if "first_notification_time" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN first_notification_time VARCHAR(5) NOT NULL DEFAULT '07:00'"))
        # Раньше travel_mode принимал любую строку; теперь допустимы только два значения.
        connection.execute(text("UPDATE users SET travel_mode='public_transport' WHERE travel_mode IS NULL OR travel_mode NOT IN ('public_transport','personal','walking')"))


def _normalize_lesson_locations() -> None:
    """Старые занятия из ГУАП хранили «52-35 (Б. Морская 67)» в room и кафедру в campus.

    Раскладываем: room — только аудитория («52-35»), campus — каноническое имя
    корпуса («Б. Морская, 67»), кафедра уходит в notes. Идемпотентно.
    """
    from campus_catalog import split_location
    columns = {c["name"] for c in inspect(engine).get_columns("lessons")}
    if not {"room", "campus", "notes"} <= columns:
        return
    with engine.begin() as connection:
        rows = connection.execute(text("SELECT id, room, campus, notes FROM lessons")).fetchall()
        for lesson_id, room, campus, notes in rows:
            room = room or ""
            campus = campus or ""
            looks_old = "(" in room or "кафедр" in campus.lower()
            if not looks_old:
                continue
            new_room, new_campus = split_location(room)
            if not new_room and not new_campus:
                continue
            new_notes = notes or ""
            department = campus.strip()
            if department and "кафедра" not in new_notes.lower():
                new_notes = (new_notes + ("; " if new_notes else "") + "кафедра: " + department)[:4000]
            connection.execute(
                text("UPDATE lessons SET room=:room, campus=:campus, notes=:notes WHERE id=:id"),
                {"room": new_room[:80], "campus": new_campus[:180], "notes": new_notes, "id": lesson_id},
            )


def apply_migrations() -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (version VARCHAR(120) PRIMARY KEY, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
        exists = connection.execute(text("SELECT version FROM schema_migrations WHERE version=:version"), {"version": SCHEMA_VERSION}).first()
    if exists:
        return
    # SQLAlchemy emits dialect-correct CREATE TABLE IF NOT EXISTS statements.
    Base.metadata.create_all(bind=engine)
    _ensure_route_uniqueness()
    lesson_columns = {c["name"] for c in inspect(engine).get_columns("lessons")}
    if "manually_edited" not in lesson_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE lessons ADD COLUMN manually_edited BOOLEAN NOT NULL DEFAULT 0"))
    if "teacher" not in lesson_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE lessons ADD COLUMN teacher VARCHAR(180) NOT NULL DEFAULT ''"))
    user_columns = {c["name"] for c in inspect(engine).get_columns("users")}
    if "weather_buffer_minutes" not in user_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN weather_buffer_minutes INTEGER NOT NULL DEFAULT 10"))
    if "evening_reminder_time" not in user_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN evening_reminder_time VARCHAR(5) NOT NULL DEFAULT '20:00'"))
    if "min_window_minutes" not in user_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN min_window_minutes INTEGER NOT NULL DEFAULT 40"))
    suggestion_columns = {c["name"] for c in inspect(engine).get_columns("schedule_suggestions")}
    if "proposed_start_time" not in suggestion_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE schedule_suggestions ADD COLUMN proposed_start_time VARCHAR(5)"))
    if "proposed_end_time" not in suggestion_columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE schedule_suggestions ADD COLUMN proposed_end_time VARCHAR(5)"))
    if not exists:
        _ensure_user_settings_columns()
        route_columns = {c["name"] for c in inspect(engine).get_columns("estimated_routes")}
        if "provider" not in route_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE estimated_routes ADD COLUMN provider VARCHAR(30) NOT NULL DEFAULT 'legacy'"))
    _normalize_lesson_locations()
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO schema_migrations (version) VALUES (:version)"), {"version": SCHEMA_VERSION})
