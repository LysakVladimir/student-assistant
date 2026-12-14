"""Shared confirmed GUAP campus coordinates and schedule matching."""
import re

CAMPUSES = {
    "morskaya": {"name": "Б. Морская, 67", "lat": 59.929560, "lon": 30.296671, "pattern": r"морск\w*\W{0,3}67"},
    "lensoveta": {"name": "Ленсовета, 14", "lat": 59.855733, "lon": 30.330457, "pattern": r"ленсовет\w*\W{0,3}14"},
    "gastello": {"name": "Гастелло, 15", "lat": 59.857477, "lon": 30.327744, "pattern": r"гастелл\w*\W{0,3}15"},
}

def resolve_campus(*texts):
    haystack = " ".join(t for t in texts if t).lower().replace("ё", "е").replace("\xa0", " ")
    for key, campus in CAMPUSES.items():
        if re.search(campus["pattern"], haystack):
            return key
    return None

def campus_point(key):
    campus = CAMPUSES[key]
    return campus["lat"], campus["lon"]


def split_location(location: str | None) -> tuple[str, str]:
    """Разбирает строку аудитории ГУАП на (аудитория, корпус).

    Поддерживает форматы:
    - «52-35 (Б. Морская 67)» -> ("52-35", "Б. Морская, 67")
    - «спортзал (Ленсовета 14)» -> ("спортзал", "Ленсовета, 14")
    - «Б.Морская, 67 – 11-11» -> ("11-11", "Б. Морская, 67")
    - «(вне сетки)» -> ("", "")

    campus_name — каноническое имя из CAMPUSES или "" если корпус не распознан.
    """
    text = " ".join((location or "").split())
    if not text:
        return "", ""
    key = resolve_campus(text)
    campus_name = CAMPUSES[key]["name"] if key else ""
    match = re.match(r"^(.*?)\s*\([^)]*\)\s*$", text)
    if match:
        return match.group(1).strip(), campus_name
    parts = re.split(r"\s+[–—-]\s+", text)
    if len(parts) >= 2:
        return parts[-1].strip(), campus_name
    return text, campus_name
