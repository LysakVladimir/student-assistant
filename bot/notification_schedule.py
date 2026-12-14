"""Deterministic daily notification schedule derived from persistent user data."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from app_models import Lesson
from geo import resolve_campus
from plan import week_parity
from notifications import parse_hhmm
from route_service import format_travel_time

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

def leave_time(lesson, minutes, buffer_minutes, day, timezone_name):
    """Время выхода = начало пары − время в дороге − запас. Время на сборы здесь НЕ учитывается."""
    parsed = parse_hhmm(lesson.start_time)
    if parsed is None or minutes is None or minutes <= 0:
        return None
    start = datetime(day.year, day.month, day.day, *parsed, tzinfo=user_zone(timezone_name))
    return start - timedelta(minutes=minutes + buffer_minutes)

def second_due(lesson, minutes, buffer_minutes, prep_minutes, day, timezone_name):
    """Момент уведомления «пора собираться» = время выхода − время на сборы (единственное место, где учитываются сборы)."""
    leave = leave_time(lesson, minutes, buffer_minutes, day, timezone_name)
    return None if leave is None else leave - timedelta(minutes=prep_minutes or 0)

def is_due(due, now_utc, grace_minutes=30):
    return due is not None and timedelta(0) <= now_utc - due.astimezone(timezone.utc) < timedelta(minutes=grace_minutes)

def format_first(plan, lesson, campus, minutes, user, adjusted_leave=None):
    if minutes is None:
        return plan + "\n\nПредполагаемое время в пути не рассчитано. Укажите домашний адрес."
    start = datetime.strptime(lesson.start_time, "%H:%M")
    leave = adjusted_leave.strftime("%H:%M") if adjusted_leave is not None else (start - timedelta(minutes=minutes + user.buffer_minutes)).strftime("%H:%M")
    return plan + f"\n\nКорпус первой пары: {campus}. Предположительно дорога займёт {minutes} мин. Предварительное время выхода: {leave}. Время примерное: для актуального времени в пути отправьте свою геолокацию."

def format_second(lesson, campus, estimate_minutes, leave):
    """Плановое сообщение «пора собираться»: сохранённая (примерная) оценка пути + предложение отправить геолокацию."""
    teacher = f" Преподаватель: {lesson.teacher}." if getattr(lesson, "teacher", "") else ""
    return (
        "Пора собираться в университет!\n\n"
        f"🏫 Корпус: {campus}. Первая пара: {lesson.start_time}.{teacher}\n"
        f"⏰ Рекомендуемое время выхода: {leave:%H:%M}.\n"
        f"🚌 Примерное время в пути: {format_travel_time(estimate_minutes)}\n\n"
        "Обращаем внимание, что время является примерным. Для получения актуального времени в пути отправьте свою геолокацию"
    )
