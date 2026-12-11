from backend.app.weather_policy import apply_weather


def _plan():
    return {"date": "2026-12-07", "departure_time": "07:10", "bag": ["тетрадь"], "disclaimer": "Оценка."}


def test_rain_advances_departure_once_and_adds_marked_umbrella():
    weather = {"available": True, "hours": [{"at": "2026-12-07T07:00", "label": "дождь", "icon": "🌧️", "precip_prob": 80}]}
    result = apply_weather(_plan(), weather, travel_mode="walking", buffer_minutes=12)
    assert result["departure_time"] == "06:58"
    assert result["weather_adjustment_minutes"] == 12
    assert result["auto_bag"] == ["зонт"] and "зонт" in result["bag"]
    assert apply_weather(_plan(), weather, travel_mode="personal", buffer_minutes=12)["departure_time"] == "07:10"


def test_unavailable_weather_keeps_base_departure():
    result = apply_weather(_plan(), {"available": False, "message": "offline"}, travel_mode="walking", buffer_minutes=15)
    assert result["departure_time"] == "07:10"
    assert result["weather_adjustment_minutes"] == 0
    assert result["weather"]["message"] == "offline"


def test_umbrella_is_suggested_when_user_disables_extra_time():
    weather = {"available": True, "hours": [{"at": "2026-12-07T07:00", "icon": "🌧️", "precip_prob": 80}]}
    result = apply_weather(_plan(), weather, travel_mode="public_transport", buffer_minutes=0)
    assert result["departure_time"] == "07:10"
    assert result["weather_adjustment_minutes"] == 0
    assert result["auto_bag"] == ["зонт"]
