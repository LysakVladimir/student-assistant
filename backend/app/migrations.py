"""Non-destructive, versioned schema bootstrap for this compact project.

Only additive migrations are allowed here. Existing tables/data are never dropped.
"""
from sqlalchemy import inspect, text

from .db import Base, engine

SCHEMA_VERSION = "2026_12_04_geoapify_routes_v2"


def _ensure_user_settings_columns() -> None:
    """Добавляет users.first_notification_time в уже существующую БД (create_all колонки не добавляет)."""
    columns = {c["name"] for c in inspect(engine).get_columns("users")}
    with engine.begin() as connection:
        if "first_notification_time" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN first_notification_time VARCHAR(5) NOT NULL DEFAULT '07:00'"))
        # Раньше travel_mode принимал любую строку; теперь допустимы только два значения.
        connection.execute(text("UPDATE users SET travel_mode='public_transport' WHERE travel_mode IS NULL OR travel_mode NOT IN ('public_transport','personal')"))


def apply_migrations() -> None:
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (version VARCHAR(120) PRIMARY KEY, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"))
        exists = connection.execute(text("SELECT version FROM schema_migrations WHERE version=:version"), {"version": SCHEMA_VERSION}).first()
    if exists:
        return
    # SQLAlchemy emits dialect-correct CREATE TABLE IF NOT EXISTS statements.
    Base.metadata.create_all(bind=engine)
    if not exists:
        _ensure_user_settings_columns()
        route_columns = {c["name"] for c in inspect(engine).get_columns("estimated_routes")}
        if "provider" not in route_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE estimated_routes ADD COLUMN provider VARCHAR(30) NOT NULL DEFAULT 'legacy'"))
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO schema_migrations (version) VALUES (:version)"), {"version": SCHEMA_VERSION})
