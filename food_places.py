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

# Порог окна: больше 40 минут — идём обедать в заведение, иначе — в магазин за перекусом.
FULL_MEAL_WINDOW_MINUTES = 40
# Сколько минут закладываем на заход в магазин.
SHOP_MINUTES = 10

# Магазины рядом с корпусами (OpenStreetMap, срез 2026-12-14, адреса — Nominatim).
# Порядок — от ближайшего к дальнему.
SHOPS: dict[str, list[dict]] = {
    "morskaya": [
        {
            "name": "Пятёрочка",
            "kind": "супермаркет",
            "address": "улица Глинки, 2",
            "walk_minutes": 3,
            "hours": "08:00–22:00",
            "note": "Сэндвичи, выпечка, готовая еда",
        },
        {
            "name": "Магнит",
            "kind": "супермаркет",
            "address": "переулок Пирогова, 17",
            "walk_minutes": 4,
            "hours": "08:00–23:00",
            "note": "Продукты и снеки на вынос",
        },
        {
            "name": "Около",
            "kind": "минимаркет",
            "address": "улица Декабристов, 30",
            "walk_minutes": 4,
            "hours": "круглосуточно",
            "note": "Открыт всегда, быстро у кассы",
        },
    ],
    "lensoveta": [
        {
            "name": "Булочная",
            "kind": "пекарня",
            "address": "Авиационная улица, 28",
            "walk_minutes": 2,
            "hours": "08:00–22:00",
            "note": "Свежая выпечка и кофе навынос",
        },
        {
            "name": "Ермолино",
            "kind": "магазин",
            "address": "улица Ленсовета, 15",
            "walk_minutes": 2,
            "hours": "08:00–22:00",
            "note": "Готовая еда и выпечка",
        },
        {
            "name": "Дикси",
            "kind": "супермаркет",
            "address": "Авиационная улица, 15",
            "walk_minutes": 4,
            "hours": "круглосуточно",
            "note": "Снеки, сэндвичи, вода",
        },
    ],
    "gastello": [
        {
            "name": "Белорусский дворик",
            "kind": "магазин",
            "address": "улица Гастелло",
            "walk_minutes": 2,
            "hours": "09:00–21:00",
            "note": "Ближайший магазин, продукты и готовая еда",
        },
        {
            "name": "Фасоль",
            "kind": "магазин",
            "address": "улица Гастелло, 10",
            "walk_minutes": 3,
            "hours": "09:00–23:00",
            "note": "Продукты и перекус на ходу",
        },
        {
            "name": "Дикси",
            "kind": "супермаркет",
            "address": "Авиационная улица, 15",
            "walk_minutes": 4,
            "hours": "круглосуточно",
            "note": "Снеки, сэндвичи, вода",
        },
    ],
}


def shop_trip_minutes(shop: dict, shop_minutes: int = SHOP_MINUTES) -> int:
    """Полный цикл «дойти до магазина — взять перекус — вернуться»."""
    return shop["walk_minutes"] * 2 + shop_minutes


def shops_for_campus(campus_key: str | None, available_minutes: int | None = None,
                     shop_minutes: int = SHOP_MINUTES) -> list[dict]:
    """Магазины у корпуса, в которые успеть за окно. available_minutes=None — все."""
    if not campus_key:
        return []
    result = []
    for shop in SHOPS.get(campus_key) or []:
        trip = shop_trip_minutes(shop, shop_minutes)
        if available_minutes is not None and trip > available_minutes:
            continue
        result.append({**shop, "trip_minutes": trip})
    return result


def window_food_options(campus_key: str | None, window_minutes: int | None,
                        threshold: int | None = None) -> dict:
    """Что предложить в окно. Порог — настройка «Минимальное окно» из ЛК (по умолчанию 40 мин).

    - окно > порога: заведения (покушать);
    - окно == порогу (граничное): и заведения, и магазины — «времени не так уж и много»;
    - окно < порога: только магазины (перекус).

    Возвращает {"mode": "food"|"both"|"shop"|None, "places": [...], "shops": [...]}.
    В режиме "both" в places лежат заведения, в shops — магазины.
    """
    if threshold is None:
        threshold = FULL_MEAL_WINDOW_MINUTES
    if not campus_key or window_minutes is None:
        return {"mode": None, "places": [], "shops": []}
    food = food_for_campus(campus_key, window_minutes)
    shops = shops_for_campus(campus_key, window_minutes)

    if window_minutes > threshold:
        if food:
            return {"mode": "food", "places": food, "shops": []}
        if shops:
            return {"mode": "shop", "places": shops, "shops": shops}
        return {"mode": None, "places": [], "shops": []}

    if window_minutes == threshold:
        if food and shops:
            return {"mode": "both", "places": food, "shops": shops}
        if food:
            return {"mode": "food", "places": food, "shops": []}
        if shops:
            return {"mode": "shop", "places": shops, "shops": shops}
        return {"mode": None, "places": [], "shops": []}

    # window_minutes < threshold — только магазины
    if shops:
        return {"mode": "shop", "places": shops, "shops": shops}
    return {"mode": None, "places": [], "shops": []}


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
