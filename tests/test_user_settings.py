from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.app.schemas import UserPatch
from bot.notifications import is_first_notification_due, parse_hhmm


def test_travel_mode_accepts_only_two_values():
    assert UserPatch(travel_mode="public_transport").travel_mode == "public_transport"
    assert UserPatch(travel_mode="personal").travel_mode == "personal"
    with pytest.raises(ValidationError):
        UserPatch(travel_mode="helicopter")


@pytest.mark.parametrize("value", ["07:00", "00:00", "23:59", "08:30"])
def test_first_notification_time_valid(value):
    assert UserPatch(first_notification_time=value).first_notification_time == value


@pytest.mark.parametrize("value", ["", "7:00", "24:00", "12:60", "abc", "07:00:00"])
def test_first_notification_time_invalid(value):
    with pytest.raises(ValidationError):
        UserPatch(first_notification_time=value)


def test_parse_hhmm():
    assert parse_hhmm("07:30") == (7, 30)
    assert parse_hhmm("") is None and parse_hhmm(None) is None and parse_hhmm("25:00") is None


def test_first_notification_window():
    at = lambda h, m: datetime(2026, 12, 3, h, m, 20)
    assert is_first_notification_due("07:00", at(7, 0))
    assert is_first_notification_due("07:00", at(7, 29))      # догоняем, если бот был недоступен
    assert not is_first_notification_due("07:00", at(6, 59))  # раньше срока
    assert not is_first_notification_due("07:00", at(7, 30))  # окно догона закончилось
    assert not is_first_notification_due("bad", at(7, 0))
