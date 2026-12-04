"""Deterministic daily notification schedule derived from persistent user data."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from app_models import Lesson
from geo import resolve_campus
from plan import week_parity
from notifications import parse_hhmm

FIXED_BUFFER_MINUTES = 30

def user_zone(name):
    try:
        return ZoneInfo(name or "Europe/Moscow")
    except Exception:
        return ZoneInfo("Europe/Moscow")

def first_lesson(db, user, day):
    parity = week_parity(day)
    rows = db.query(Lesson).filter_by(user_id=user.id, weekday=day.weekday(), active=True).order_by(Lesson.start_time).all()
    lessons = [row for row in rows if row.week_parity in ("both", parity)]
    return lessons[0] if lessons else None

def first_due(user, day):
    value = parse_hhmm(user.first_notification_time)
    if value is None:
        return None
    return datetime(day.year, day.month, day.day, *value, tzinfo=user_zone(user.timezone))

def second_due(lesson, minutes, buffer_minutes, day, timezone_name):
    parsed = parse_hhmm(lesson.start_time)
    if parsed is None or minutes is None or minutes <= 0:
        return None
    start = datetime(day.year, day.month, day.day, *parsed, tzinfo=user_zone(timezone_name))
    return start - timedelta(minutes=minutes + buffer_minutes + FIXED_BUFFER_MINUTES)

def is_due(due, now_utc, grace_minutes=30):
    return due is not None and timedelta(0) <= now_utc - due.astimezone(timezone.utc) < timedelta(minutes=grace_minutes)

def format_first(plan, lesson, campus, minutes, user):
    if minutes is None:
        return plan + "\n\nПредполагаемое время в пути не рассчитано. Укажите домашний адрес."
    start = datetime.strptime(lesson.start_time, "%H:%M")
    leave = (start - timedelta(minutes=minutes + user.buffer_minutes + FIXED_BUFFER_MINUTES)).strftime("%H:%M")
    return plan + f"\n\nКорпус первой пары: {campus}. Предположительно дорога займёт {minutes} мин. Предварительное время выхода: {leave}. Время на сборы ({user.prep_minutes} мин.) учтите до выхода. Более точное время сообщим отдельно перед занятием, если вы добровольно отправите геопозицию."

def format_second(lesson, campus, due, actual_minutes):
    base = f"Пора собираться в университет!\nКорпус: {campus}. Первая пара: {lesson.start_time}.\nВремя уведомления: {due:%H:%M}."
    if actual_minutes is None:
        return base + "\nАктуальное время в пути не удалось рассчитать: свежая геопозиция или маршрут Geoapify недоступны. Предполагаемое время не является актуальным."
    return base + f"\nАктуальное время в пути: {actual_minutes} мин. Источник: Geoapify / OpenStreetMap.\nhttps://www.geoapify.com/"
