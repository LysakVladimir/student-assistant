"""Чистая логика «времени первого уведомления» (без aiogram/SQLAlchemy — легко тестируется)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# Если бот был недоступен в назначенную минуту, уведомление ещё уйдёт в течение этого окна.
CATCHUP_MINUTES = 30


def parse_hhmm(value: str | None) -> tuple[int, int] | None:
    try:
        hour, minute = (int(x) for x in (value or "").split(":"))
    except ValueError:
        return None
    return (hour, minute) if 0 <= hour <= 23 and 0 <= minute <= 59 else None


def local_now(tz_name: str | None, default_tz: str = "Europe/Moscow") -> datetime:
    for name in (tz_name, default_tz):
        try:
            return datetime.now(ZoneInfo(name or default_tz))
        except Exception:  # неизвестная зона или нет базы tzdata
            continue
    return datetime.now()


def is_first_notification_due(setting: str | None, now: datetime, catchup_minutes: int = CATCHUP_MINUTES) -> bool:
    parsed = parse_hhmm(setting)
    if not parsed:
        return False
    due = now.replace(hour=parsed[0], minute=parsed[1], second=0, microsecond=0)
    return timedelta(0) <= now - due < timedelta(minutes=catchup_minutes)
