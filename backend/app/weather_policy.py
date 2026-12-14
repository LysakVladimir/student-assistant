"""Pure, deterministic weather adjustment for a daily plan."""
from datetime import datetime, timedelta


def apply_weather(plan: dict, forecast: dict, *, travel_mode: str, buffer_minutes: int) -> dict:
    plan = {**plan, "weather": None, "weather_adjustment_minutes": 0, "auto_bag": []}
    if not plan.get("departure_time") or not forecast.get("available"):
        plan["weather"] = {"available": False, "message": forecast.get("message", "Прогноз недоступен; погодная поправка не применена")}
        return plan
    departure = datetime.fromisoformat(f'{plan["date"]}T{plan["departure_time"]}')
    samples = []
    for item in forecast.get("forecast_hours", forecast.get("hours", [])):
        try:
            at = datetime.fromisoformat(item["at"])
        except (KeyError, TypeError, ValueError):
            continue
        if abs((at - departure).total_seconds()) <= 3 * 3600:
            samples.append((abs((at - departure).total_seconds()), item))
    if not samples:
        plan["weather"] = {"available": False, "message": "Прогноз на время выхода недоступен; погодная поправка не применена"}
        return plan
    sample = min(samples, key=lambda item: item[0])[1]
    wet = (sample.get("precip_prob") or 0) >= 60 or sample.get("icon") in {"🌧️", "⛈️", "🌨️"}
    exposed_to_weather = travel_mode in {"walking", "public_transport"}
    extra = buffer_minutes if wet and exposed_to_weather else 0
    plan["weather"] = {"available": True, "at": sample["at"], "label": sample.get("label"),
                       "precip_prob": sample.get("precip_prob"), "rain_expected": wet}
    plan["weather_adjustment_minutes"] = extra
    if wet and exposed_to_weather:
        plan["auto_bag"] = ["зонт"]
        plan["bag"] = sorted(set(plan["bag"]) | {"зонт"})
        plan["disclaimer"] += " Зонт добавлен автоматически по прогнозу дождя."
    if extra:
        plan["departure_time"] = (departure - timedelta(minutes=extra)).strftime("%H:%M")
        plan["disclaimer"] += f" Погодная поправка: {extra} мин."
    return plan
