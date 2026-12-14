"""Проверенные точки, где можно поесть рядом с корпусами ГУАП.

Данные собраны из OpenStreetMap (api.openstreetmap.org, срез 2026-12-14) и проверены
обратным геокодированием Nominatim: у каждой точки есть реальный адрес, координаты
и часы работы. Расстояние — по прямой от корпуса, время ходьбы округлено из расчёта
~80 м/мин.

Каталог статический намеренно: список короткий и меняется редко, а публичный Overpass
в этом окружении отвечает ошибкой. Живой поиск (`backend/app/places.py`) остаётся
дополнением, а этот каталог гарантирует, что в окно всегда есть что предложить.
"""
from __future__ import annotations

# Порядок внутри корпуса — от ближайшего к дальнему.
FOOD_PLACES: dict[str, list[dict]] = {
    "morskaya": [
        {
            "name": "Клюква",
            "kind": "столовая",
            "address": "Прачечный переулок, 3",
            "walk_minutes": 3,
            "hours": "09:00–19:00",
            "note": "Быстрый обед, ближе всех к корпусу",
        },
        {
            "name": "Столовая №37",
            "kind": "столовая",
            "address": "улица Декабристов, 22–24",
            "walk_minutes": 5,
            "hours": "08:00–21:00",
            "note": "Классическая раздача: суп, второе, компот",
        },
        {
            "name": "Ваша столовая",
            "kind": "столовая",
            "address": "улица Декабристов, 16",
            "walk_minutes": 5,
            "hours": "09:00–22:00",
            "note": "Большие порции, еда по весу",
        },
        {
            "name": "Теремок",
            "kind": "блинная",
            "address": "Галерная улица, 26",
            "walk_minutes": 5,
            "hours": "08:00–22:00",
            "note": "Блины и супы, быстро и недорого",
        },
    ],
    "lensoveta": [
        {
            "name": "Чисто по-Питерски",
            "kind": "фастфуд",
            "address": "улица Ленсовета, 16",
            "walk_minutes": 1,
            "hours": "круглосуточно",
            "note": "Соседний дом, открыто и в позднее окно",
        },
        {
            "name": "Пирамида",
            "kind": "фастфуд",
            "address": "Авиационная улица, 15",
            "walk_minutes": 4,
            "hours": "круглосуточно",
            "note": "Курица и гарниры, работает всегда",
        },
        {
            "name": "Столовая",
            "kind": "столовая",
            "address": "улица Типанова, 3",
            "walk_minutes": 4,
            "hours": "10:00–20:00",
            "note": "Домашняя еда по весу",
        },
        {
            "name": "Пельменная",
            "kind": "пельменная",
            "address": "Авиационная улица, 18",
            "walk_minutes": 4,
            "hours": "10:00–20:00",
            "note": "Пельмени и вареники, порции большие",
        },
    ],
    "gastello": [
        {
            "name": "Белые ночи",
            "kind": "кафе",
            "address": "улица Ленсовета, 10",
            "walk_minutes": 3,
            "hours": "круглосуточно",
            "note": "Ближайший вариант, без выходных",
        },
        {
            "name": "Пирамида",
            "kind": "фастфуд",
            "address": "Авиационная улица, 15",
            "walk_minutes": 4,
            "hours": "круглосуточно",
            "note": "Курица и гарниры, работает всегда",
        },
        {
            "name": "Чисто по-Питерски",
            "kind": "фастфуд",
            "address": "улица Ленсовета, 16",
            "walk_minutes": 4,
            "hours": "круглосуточно",
            "note": "Быстрый обед, недорого",
        },
        {
            "name": "Пельменная",
            "kind": "пельменная",
            "address": "Авиационная улица, 18",
            "walk_minutes": 4,
            "hours": "10:00–20:00",
            "note": "Пельмени и вареники, порции большие",
        },
    ],
}

# Сколько минут закладываем на сам обед, помимо дороги туда и обратно.
# 15 минут — это «взять с собой / быстро перекусить», а не полноценный обед в зале.
MEAL_MINUTES = 15


def eat_trip_minutes(place: dict, meal_minutes: int = MEAL_MINUTES) -> int:
    """Полный цикл «дойти — поесть — вернуться»."""
    return place["walk_minutes"] * 2 + meal_minutes


def food_for_campus(campus_key: str | None, available_minutes: int | None = None,
                    meal_minutes: int = MEAL_MINUTES) -> list[dict]:
    """Точки у корпуса, в которые реально успеть за окно.

    available_minutes=None — вернуть все точки корпуса (витрина без окна).
    Результат отсортирован по времени ходьбы и дополнен полем trip_minutes.
    """
    if not campus_key:
        return []
    places = FOOD_PLACES.get(campus_key) or []
    result = []
    for place in places:
        trip = eat_trip_minutes(place, meal_minutes)
        if available_minutes is not None and trip > available_minutes:
            continue
        result.append({**place, "trip_minutes": trip})
    return result
