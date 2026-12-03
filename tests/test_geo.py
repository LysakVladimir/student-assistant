from types import SimpleNamespace

import pytest

from bot.geo import (CAMPUSES, campus_point, distance_m, first_with_campus, is_in_spb, resolve_campus,
                     transport_code, yandex_route_url)


@pytest.mark.parametrize("text,key", [
    ("52-35\xa0(Б. Морская 67)", "morskaya"),
    ("Б.Морская, 67 – 11-11", "morskaya"),
    ("спортзал (Ленсовета 14)", "lensoveta"),
    ("12-03 (Гастелло 15)", "gastello"),
    ("(вне сетки)", None),
    ("Кафедра 41", None),
    ("Большая Морская 6", None),
])
def test_resolve_campus(text, key):
    assert resolve_campus(text) == key


def test_campus_is_found_in_room_even_if_campus_field_has_department():
    # Реально ГУАП отдаёт корпус в «аудитории», а в campus попадает кафедра.
    assert resolve_campus("52-35 (Б. Морская 67)", "Кафедра 41") == "morskaya"
    assert resolve_campus("", None) is None


def test_campus_coordinates():
    assert campus_point("morskaya") == (59.929560, 30.296671)
    assert campus_point("lensoveta") == (59.855733, 30.330457)
    assert campus_point("gastello") == (59.857477, 30.327744)
    assert all(is_in_spb(*campus_point(k)) for k in CAMPUSES)


def test_spb_check():
    assert is_in_spb(59.9398, 30.3146)       # центр
    assert is_in_spb(59.80, 30.27)           # Пулково-район
    assert not is_in_spb(55.7558, 37.6173)   # Москва
    assert not is_in_spb(0.0, 0.0)           # типичная «битая» геопозиция


def test_distance_and_transport_and_url():
    assert distance_m(campus_point("lensoveta"), campus_point("gastello")) == pytest.approx(246, abs=5)
    assert transport_code("personal") == "1" and transport_code("public_transport") == "2" and transport_code(None) == "2"
    url = yandex_route_url((59.9, 30.3), (59.93, 30.29), "2")
    assert "mode=routes" in url and "rtt=mt" in url and "59.9%2C30.3~59.93%2C30.29" in url
    assert "rtt=auto" in yandex_route_url((59.9, 30.3), (59.93, 30.29), "1")


def test_first_with_campus_skips_lessons_without_building():
    online = SimpleNamespace(room="(вне сетки)", campus="Кафедра 41", subject="Онлайн")
    onsite = SimpleNamespace(room="12-03 (Гастелло 15)", campus="Кафедра 41", subject="Лекция")
    lesson, key = first_with_campus([online, onsite])
    assert lesson is onsite and key == "gastello"
    assert first_with_campus([online]) is None
