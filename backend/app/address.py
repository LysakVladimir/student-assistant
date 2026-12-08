"""Разбор домашнего адреса. Формат: «Город, улица, дом» — город указывается первым, до первой запятой."""
import re

LATIN_RE = re.compile(r"[A-Za-z]")
# «г. Москва», «г Москва», «город Москва»; «Гатчина» не затрагивается (после «г» нет точки или пробела).
_CITY_PREFIX_RE = re.compile(r"^(?:г\.\s*|г\s+|город\s+)", re.IGNORECASE)


def extract_city(address: str | None) -> str:
    """Город из адреса: всё до первой запятой, без префикса «г.»."""
    first_part = (address or "").split(",", 1)[0].strip()
    return _CITY_PREFIX_RE.sub("", first_part).strip()
