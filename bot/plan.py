import os
from datetime import date, timedelta, datetime
from app_models import Lesson, BagRule, EstimatedRoute
from geo import first_with_campus, resolve_campus
from campus_catalog import split_location
from food_places import window_food_options
from route_service import format_travel_time
from notifications import local_now
TYPES={"lecture":"лекция","seminar":"семинар","lab":"лабораторная","physical":"физкультура","exam":"экзамен","other":"занятие"}
NO_LESSONS_TEXT="Занятий в расписании нет."
DAYS=["Понедельник","Вторник","Среда","Четверг","Пятница","Суббота","Воскресенье"]

def week_parity(on: date) -> str:
    """"odd"/"even" — та же логика, что в backend (ODD_WEEK_REFERENCE = любая дата нечётной недели)."""
    ref = None
    raw = os.getenv("ODD_WEEK_REFERENCE", "").strip()
    if raw:
        ref = date.fromisoformat(raw)
    if ref is None:
        if os.getenv("APP_ENVIRONMENT", "development") == "production":
            raise RuntimeError("ODD_WEEK_REFERENCE must be a verified odd GUAP week date")
        year = on.year if on >= date(on.year, 9, 1) else on.year - 1
        ref = date(year, 9, 1)
    weeks = ((on - timedelta(days=on.weekday())) - (ref - timedelta(days=ref.weekday()))).days // 7
    return "odd" if weeks % 2 == 0 else "even"

TRAVEL_NOTE="Ориентировочное время в пути: {time} Актуальное время может отличаться."

def estimated_minutes(db, user, campus_key):
    """Время в пути до корпуса, сохранённое при смене домашнего адреса (None — нет данных или адрес/транспорт уже другие)."""
    row=db.query(EstimatedRoute).filter_by(user_id=user.id, campus_key=campus_key).order_by(
        EstimatedRoute.calculated_at.desc(), EstimatedRoute.id.desc()).first()
    if row and row.provider=="Geoapify" and row.address==user.home_address and row.travel_mode==user.travel_mode:
        return row.minutes
    return None

def plan_text(db, user, day="today", target_date=None, include_departure=True):
    target=target_date or (date.today()+(timedelta(days=1) if day=="tomorrow" else timedelta()))
    parity=week_parity(target)
    rows=db.query(Lesson).filter_by(user_id=user.id, weekday=target.weekday(), active=True).order_by(Lesson.start_time).all()
    lessons=[l for l in rows if l.week_parity in ("both", parity)]
    lines=[f"📅 План на {DAYS[target.weekday()]}, {target:%d.%m} ({'нечётная' if parity=='odd' else 'чётная'} неделя)"]
    if not lessons:
        lines.append(NO_LESSONS_TEXT)
    else:
        for l in lessons:
            teacher = f" · {l.teacher}" if getattr(l, "teacher", "") else ""
            room = getattr(l, "room", "") or ""
            campus = getattr(l, "campus", "") or ""
            if "(" in room or "кафедр" in campus.lower():
                clean_room, detected_campus = split_location(room)
                if detected_campus:
                    room = clean_room
                    if not campus or "кафедр" in campus.lower():
                        campus = detected_campus
            place = " ".join(x for x in (room, campus) if x)
            lines.append(f"• {l.start_time}–{l.end_time} {l.subject} ({TYPES.get(l.lesson_type,l.lesson_type)}) {place}{teacher}")
    bag=set()
    for r in db.query(BagRule).filter_by(user_id=user.id, enabled=True).all():
        if r.match_type=="always" or any((r.match_type=="type" and l.lesson_type==r.match_value) or (r.match_type=="keyword" and r.match_value.lower() in l.subject.lower()) for l in lessons):
            bag.update(x.strip() for x in r.items.split(",") if x.strip())
    for l in lessons:
        if l.lesson_type=="physical": bag.update(["спортивная форма","спортивная обувь"])
        if l.lesson_type=="lab": bag.update(["методичка","тетрадь"])
        if l.lesson_type=="exam": bag.update(["студенческий билет","ручки"])
    lines += ["", "🎒 Рюкзак:", "• "+("\n• ".join(sorted(bag)) if bag else "правила не настроены")]
    threshold = getattr(user, "min_window_minutes", 40) or 40
    windows=[]
    for a,b in zip(lessons,lessons[1:]):
        mins=int((datetime.strptime(b.start_time,"%H:%M")-datetime.strptime(a.end_time,"%H:%M")).total_seconds()/60)
        campus_key=resolve_campus(getattr(a,"room",""), getattr(a,"campus",""))
        options=window_food_options(campus_key, mins, threshold=threshold) if campus_key else {"mode":None,"places":[],"shops":[]}
        # Короткие окна (< порога) показываем, только если в них есть куда сходить за перекусом.
        if mins<threshold and not options.get("places"): continue
        windows.append({"mins": mins, "line": f"{a.end_time}–{b.start_time} ({mins} мин.)", "options": options})
    # Подсказки «где поесть / магазин» показываем только для одного — самого большого окна.
    best = max((w for w in windows if w["options"].get("mode") and w["options"].get("places")),
               key=lambda w: w["mins"], default=None)
    window_lines=[]
    for w in windows:
        line=w["line"]
        if w is best:
            options=w["options"]
            mode=options.get("mode")
            places=options.get("places") or []
            shops=options.get("shops") or []
            if mode=="food" and places:
                picks="; ".join(f"{p['name']} ({p['kind']}, {p['walk_minutes']} мин. пешком, {p['hours']})" for p in places[:3])
                line+=f"\n   🍽 Где поесть: {picks}"
            elif mode=="both" and places and shops:
                picks="; ".join(f"{p['name']} ({p['kind']}, {p['walk_minutes']} мин. пешком, {p['hours']})" for p in places[:3])
                shop_picks="; ".join(f"{p['name']} ({p['kind']}, {p['walk_minutes']} мин. пешком, {p['hours']})" for p in shops[:3])
                line+=f"\n   ⏳ Времени не так уж и много: можно сходить покушать — {picks}; или в магазин за перекусом — {shop_picks}"
            elif mode=="shop" and places:
                picks="; ".join(f"{p['name']} ({p['kind']}, {p['walk_minutes']} мин. пешком, {p['hours']})" for p in places[:3])
                line+=f"\n   🛒 Магазины рядом: {picks}"
        window_lines.append(line)
    lines += ["", "🪟 Окна:", "• "+("\n• ".join(window_lines) if window_lines else "не обнаружены")]
    if lessons and include_departure:
        first=lessons[0]
        start=datetime.strptime(first.start_time,"%H:%M")
        campus_key=resolve_campus(first.room, first.campus)
        estimate=estimated_minutes(db, user, campus_key) if campus_key else None
        travel=estimate if estimate is not None else user.travel_minutes
        #leave=(start-timedelta(minutes=travel+user.prep_minutes+user.buffer_minutes)).strftime("%H:%M")
        leave = (start - timedelta(minutes=travel + user.buffer_minutes)).strftime("%H:%M")
        lines += ["",f"🚪 Время выхода: {leave}",""]
        if estimate is not None:
            lines.append(TRAVEL_NOTE.format(time=format_travel_time(estimate)))
        else:
            lines.append(f"⚠️ Время в пути до корпуса не рассчитано (укажите домашний адрес с номером дома в настройках). Использовано значение по умолчанию: {format_travel_time(user.travel_minutes)}")
    return "\n".join(lines)


def find_route_target(db, user, days_ahead=7):
    """Ближайшая пара с определимым корпусом: (занятие, ключ корпуса, дата) или None.

    Сегодня учитываются только ещё не начавшиеся пары; дальше — первые пары следующих дней.
    """
    now=local_now(user.timezone)
    for offset in range(days_ahead+1):
        target=now.date()+timedelta(days=offset)
        parity=week_parity(target)
        rows=db.query(Lesson).filter_by(user_id=user.id, weekday=target.weekday(), active=True).order_by(Lesson.start_time).all()
        lessons=[l for l in rows if l.week_parity in ("both", parity)]
        if offset==0: lessons=[l for l in lessons if l.start_time>=now.strftime("%H:%M")]
        found=first_with_campus(lessons)
        if found: return found[0], found[1], target
    return None
