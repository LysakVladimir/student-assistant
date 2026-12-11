from unittest.mock import patch

from route_service import route_minutes


def test_walking_route_uses_walk_profile_and_rounded_minutes():
    seen = {}

    def fake_request(url, params):
        seen.update(params)
        return {"features": [{"properties": {"time": 601}}]}

    with patch("route_service._request", side_effect=fake_request):
        minutes = route_minutes((59.9, 30.3), (59.91, 30.31), "walking")
    assert seen["mode"] == "walk"
    assert minutes == 11
