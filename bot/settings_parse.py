"""Разбор команд /settings в чате Telegram.

Чистый модуль без побочных эффектов: те же правила, что проверяет backend, но
человеческими ключами («сборы», «утро», «транспорт»).
"""
import re

TRANSPORT_LABELS = {
    "public_transport": "общественный транспорт",
    "personal": "личный транспорт",
    "walking": "пешком",
}

TRANSPORT_ALIASES = {
    "общественный": "public_transport", "общественный транспорт": "public_transport",
    "от": "public_transport", "public_transport": "public_transport", "транспорт": "public_transport",
    "личный": "personal", "личный транспорт": "personal", "авто": "personal",
    "машина": "personal", "personal": "personal", "car": "personal",
    "пешком": "walking", "пеший": "walking", "walking": "walking", "walk": "walking",
}

# ключ в чате -> (поле в API, тип, подпись)
SETTINGS_FIELDS = {
    "адрес": ("home_address", "text", "Домашний адрес"),
    "address": ("home_address", "text", "Домашний адрес"),
    "транспорт": ("travel_mode", "mode", "Транспорт"),
    "transport": ("travel_mode", "mode", "Транспорт"),
    "путь": ("travel_minutes", "int", "Ручное время в пути, мин."),
    "travel": ("travel_minutes", "int", "Ручное время в пути, мин."),
    "сборы": ("prep_minutes", "int", "Сборы, мин."),
    "prep": ("prep_minutes", "int", "Сборы, мин."),
    "запас": ("buffer_minutes", "int", "Запас, мин."),
    "buffer": ("buffer_minutes", "int", "Запас, мин."),
    "погода": ("weather_buffer_minutes", "int", "Погодный запас, мин."),
    "weather": ("weather_buffer_minutes", "int", "Погодный запас, мин."),
    "утро": ("first_notification_time", "time", "Время утренней сводки"),
    "morning": ("first_notification_time", "time", "Время утренней сводки"),
    "вечер": ("evening_reminder_time", "time", "Вечернее напоминание"),
    "evening": ("evening_reminder_time", "time", "Вечернее напоминание"),
    "окно": ("min_window_minutes", "int", "Минимальное окно, мин."),
    "window": ("min_window_minutes", "int", "Минимальное окно, мин."),
}

FIELD_ALIASES = ", ".join(["адрес", "транспорт", "путь", "сборы", "запас", "погода", "утро", "вечер", "окно"])


def settings_text(settings: dict) -> str:
    """Карточка настроек для чата. Те же значения показывает личный кабинет Mini App."""
    mode = settings.get("travel_mode") or "public_transport"
    return "\n".join([
        "⚙️ Настройки",
        f"Домашний адрес: {settings.get('home_address') or 'не задан'}",
        f"Транспорт: {TRANSPORT_LABELS.get(mode, mode)}",
        f"Ручное время в пути: {settings.get('travel_minutes')} мин.",
        f"Сборы: {settings.get('prep_minutes')} мин.",
        f"Запас: {settings.get('buffer_minutes')} мин.",
        f"Погодный запас: {settings.get('weather_buffer_minutes')} мин.",
        f"Утренняя сводка: {settings.get('first_notification_time') or '07:00'}",
        f"Вечернее напоминание: {settings.get('evening_reminder_time') or '20:00'}",
        f"Минимальное окно: {settings.get('min_window_minutes')} мин.",
        "",
        "Изменить: /settings <поле> <значение>, например:",
        "/settings сборы 25 · /settings утро 07:30 · /settings транспорт пешком",
        f"Поля: {FIELD_ALIASES}",
    ])


def parse_setting(key: str, value: str) -> tuple[str, object]:
    """Приводит введённое в чате значение к типу поля. Возвращает (имя_поля, значение).

    Бросает ValueError с текстом для пользователя, если поле или значение неверны.
    """
    entry = SETTINGS_FIELDS.get((key or "").strip().lower())
    if entry is None:
        raise ValueError(f"Неизвестное поле. Доступно: {FIELD_ALIASES}")
    field, kind, label = entry
    raw = (value or "").strip()
    if not raw:
        raise ValueError(f"Укажите значение для «{label}»")
    if kind == "text":
        return field, raw
    if kind == "mode":
        mode = TRANSPORT_ALIASES.get(raw.lower())
        if mode is None:
            raise ValueError("Транспорт: общественный, личный или пешком")
        return field, mode
    if kind == "time":
        if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", raw):
            raise ValueError("Время укажите как ЧЧ:ММ, например 07:30")
        return field, raw.zfill(5)
    if not re.fullmatch(r"\d{1,3}", raw):
        raise ValueError(f"«{label}» — целое число минут")
    return field, int(raw)
