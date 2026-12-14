from types import SimpleNamespace

import pytest

from bot.geo import CAMPUSES, campus_point, distance_m, first_with_campus, is_in_spb, resolve_campus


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


def test_distance_between_campuses():
    assert distance_m(campus_point("lensoveta"), campus_point("gastello")) == pytest.approx(246, abs=5)



def test_first_with_campus_skips_lessons_without_building():
    online = SimpleNamespace(room="(вне сетки)", campus="Кафедра 41", subject="Онлайн")
    onsite = SimpleNamespace(room="12-03 (Гастелло 15)", campus="Кафедра 41", subject="Лекция")
    lesson, key = first_with_campus([online, onsite])
    assert lesson is onsite and key == "gastello"
    assert first_with_campus([online]) is None


def test_split_location_splits_room_and_campus():
    from campus_catalog import split_location
    assert split_location("52-35 (Б. Морская 67)") == ("52-35", "Б. Морская, 67")
    assert split_location("спортзал (Ленсовета 14)") == ("спортзал", "Ленсовета, 14")
    assert split_location("12-03 (Гастелло 15)") == ("12-03", "Гастелло, 15")
    assert split_location("Б.Морская, 67 – 11-11") == ("11-11", "Б. Морская, 67")
    assert split_location("(вне сетки)") == ("", "")
    assert split_location("") == ("", "")
    assert split_location("305") == ("305", "")
