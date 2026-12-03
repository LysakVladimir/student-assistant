"""Геоданные для маршрутов: корпуса ГУАП, проверка «точка в Санкт-Петербурге», расстояние.

Чистый модуль без внешних зависимостей (легко тестируется).
Чтобы добавить корпус, достаточно дописать запись в CAMPUSES.
"""
from __future__ import annotations

import math
import re
from urllib.parse import urlencode

# Координаты: (широта, долгота). pattern — как корпус выглядит в расписании ГУАП
# («52-35 (Б. Морская 67)», «Б.Морская, 67 – 11-11», «спортзал (Ленсовета 14)», «Гастелло 15»).
CAMPUSES: dict[str, dict] = {
    "morskaya": {"name": "Б. Морская, 67", "lat": 59.929560, "lon": 30.296671, "pattern": r"морск\w*\W{0,3}67"},
    "lensoveta": {"name": "Ленсовета, 14", "lat": 59.855733, "lon": 30.330457, "pattern": r"ленсовет\w*\W{0,3}14"},
    "gastello": {"name": "Гастелло, 15", "lat": 59.857477, "lon": 30.327744, "pattern": r"гастелл\w*\W{0,3}15"},
}

# Грубые границы Санкт-Петербурга вместе с городскими посёлками (юг, север, запад, восток).
# Это не точный контур города: цель — отсеять заведомо неверную геопозицию (глушение GPS и т.п.).
SPB_BOUNDS = (59.62, 60.25, 29.40, 30.80)

YANDEX_MAPS_URL = "https://yandex.ru/maps/"


def resolve_campus(*texts: str | None) -> str | None:
    """Ключ корпуса из CAMPUSES по строкам расписания (аудитория/корпус) или None."""
    haystack = " ".join(t for t in texts if t).lower().replace("ё", "е").replace("\xa0", " ")
    for key, campus in CAMPUSES.items():
        if re.search(campus["pattern"], haystack):
            return key
    return None


def campus_point(key: str) -> tuple[float, float]:
    campus = CAMPUSES[key]
    return campus["lat"], campus["lon"]


def is_in_spb(lat: float, lon: float) -> bool:
    south, north, west, east = SPB_BOUNDS
    return south <= lat <= north and west <= lon <= east


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Расстояние по дуге большого круга, метры."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def yandex_route_url(a: tuple[float, float], b: tuple[float, float], transport: str) -> str:
    """Ссылка на маршрут в Яндекс Картах. transport: '1' — автомобиль, '2' — общественный транспорт."""
    rtt = "auto" if transport == "1" else "mt"
    return f"{YANDEX_MAPS_URL}?{urlencode({'mode': 'routes', 'rtext': f'{a[0]},{a[1]}~{b[0]},{b[1]}', 'rtt': rtt})}"


def transport_code(travel_mode: str | None) -> str:
    """Настройка пользователя -> код транспорта парсера: личный = автомобиль, иначе общественный."""
    return "1" if travel_mode == "personal" else "2"


def first_with_campus(lessons) -> tuple[object, str] | None:
    """Первое занятие, у которого корпус удалось определить: (занятие, ключ корпуса)."""
    for lesson in lessons:
        key = resolve_campus(getattr(lesson, "room", ""), getattr(lesson, "campus", ""))
        if key:
            return lesson, key
    return None
