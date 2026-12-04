"""Геоданные для маршрутов: корпуса ГУАП, проверка «точка в Санкт-Петербурге», расстояние.

Чистый модуль без внешних зависимостей (легко тестируется).
Чтобы добавить корпус, достаточно дописать запись в CAMPUSES.
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

# Координаты: (широта, долгота). pattern — как корпус выглядит в расписании ГУАП
# («52-35 (Б. Морская 67)», «Б.Морская, 67 – 11-11», «спортзал (Ленсовета 14)», «Гастелло 15»).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from campus_catalog import CAMPUSES, resolve_campus, campus_point

# Грубые границы Санкт-Петербурга вместе с городскими посёлками (юг, север, запад, восток).
# Это не точный контур города: цель — отсеять заведомо неверную геопозицию (глушение GPS и т.п.).
SPB_BOUNDS = (59.62, 60.25, 29.40, 30.80)

def is_in_spb(lat: float, lon: float) -> bool:
    south, north, west, east = SPB_BOUNDS
    return south <= lat <= north and west <= lon <= east


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Расстояние по дуге большого круга, метры."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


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
