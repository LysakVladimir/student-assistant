from datetime import date, datetime, timedelta
import hmac
from fastapi import FastAPI, Depends, HTTPException, Header, Body
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from .db import get_db
from .migrations import apply_migrations
from .models import (EstimatedRoute, User, Lesson, BagRule, TelegramChat, ChatAccess, ChatAISetting, ChatMessage, MemoryFact,
                     MonitorRule, AIUserSetting, AIProviderState, AnalysisQueue, AttachmentPayload, LLMCallLog,
                     AgentConversation, AgentNotification, LLMUsage, RouteAttempt, BagTaken, ScheduleSuggestion, UserTaskState)
from .schemas import UserPatch, LessonIn, BagRuleIn, LessonParseIn, ChatSettingsIn, MonitorRuleIn, AgentChatIn, AISettingsIn
from .config import settings
from route_service import RouteUnavailable, estimate_all
from campus_catalog import CAMPUSES
from food_places import food_for_campus, window_food_options
from .security import current_user
from .services import build_plan, save_guap_schedule, current_week_parity, get_weather_forecast
from .weather_policy import apply_weather
from .places import find_places
from .window_routes import refine_windows
from .agent import agent_reply
from .memory import accessible_chat_ids, ingest_message, process_analysis_queue, purge_expired, search_messages
from . import ai_runtime, provider_client

import logging

logger = logging.getLogger(__name__)

apply_migrations()
app = FastAPI(title="StudyPilot API", version="0.1.0", description="Backend универсального интеллектуального ассистента студента")
app.add_middleware(CORSMiddleware, allow_origins=[x.strip() for x in settings.cors_origins.split(",") if x.strip()] if settings.cors_origins else (["*"] if settings.app_environment != "production" else []), allow_credentials=False, allow_methods=["*"], allow_headers=["*"])

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/api/me")
def get_me(user: User = Depends(current_user)):
    return settings_payload(user)


@app.delete("/api/me/data")
def delete_my_data(confirm: str = Body(embed=True), db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Explicitly erase this account's records and authored group messages.

    Shared chat settings and messages from other authors remain intact.
    """
    if confirm != "DELETE MY DATA":
        raise HTTPException(400, "Для удаления подтвердите точной фразой DELETE MY DATA")
    authored_ids = [row[0] for row in db.query(ChatMessage.id).filter_by(author_telegram_id=user.telegram_id).all()]
    if authored_ids:
        db.query(ScheduleSuggestion).filter(ScheduleSuggestion.source_message_id.in_(authored_ids)).delete(synchronize_session=False)
        db.query(MonitorRule).filter(MonitorRule.last_message_id.in_(authored_ids)).update(
            {MonitorRule.last_message_id: None}, synchronize_session=False)
        fact_ids = [row[0] for row in db.query(MemoryFact.id).filter(MemoryFact.source_message_id.in_(authored_ids)).all()]
        if fact_ids:
            db.query(UserTaskState).filter(UserTaskState.fact_id.in_(fact_ids)).delete(synchronize_session=False)
            db.query(MemoryFact).filter(MemoryFact.supersedes_id.in_(fact_ids)).update(
                {MemoryFact.supersedes_id: None}, synchronize_session=False)
            db.query(MemoryFact).filter(MemoryFact.id.in_(fact_ids)).delete(synchronize_session=False)
        db.query(AttachmentPayload).filter(AttachmentPayload.message_id.in_(authored_ids)).delete(synchronize_session=False)
        db.query(AnalysisQueue).filter(AnalysisQueue.message_id.in_(authored_ids)).delete(synchronize_session=False)
        db.query(ChatMessage).filter(ChatMessage.id.in_(authored_ids)).delete(synchronize_session=False)
    for model in (EstimatedRoute, RouteAttempt, BagTaken, ScheduleSuggestion, UserTaskState, AgentNotification, AgentConversation, LLMCallLog, LLMUsage,
                  MonitorRule, AIUserSetting, ChatAccess, BagRule, Lesson):
        db.query(model).filter(model.user_id == user.id).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    return {"ok": True}

def route_error_text(exc: Exception) -> str:
    """Понятное пользователю объяснение, почему не удалось рассчитать время в пути."""
    text = str(exc).lower()
    if "api key" in text:
        return "сервис расчёта маршрутов не настроен (нет ключа Geoapify)"
    if "limit" in text:
        return "достигнут лимит запросов к сервису маршрутов, попробуйте позже"
    if "unavailable" in text:
        return "сервис маршрутов временно недоступен"
    if "full home address" in text:
        return "укажите полный адрес: город, улица, дом (через запятую)"
    if "not recognized" in text:
        return "адрес не распознан, проверьте город, улицу и номер дома"
    if " route " in text:
        return "для этого адреса не нашлось маршрута выбранным видом транспорта"
    return "не удалось рассчитать время в пути"


@app.patch("/api/me")
def patch_me(payload: UserPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Сохраняет настройки. Расчёт времени в пути — отдельный шаг: если он не удался, остальные настройки
    всё равно сохраняются, а причина возвращается в `routes_error`."""
    return save_user_settings(db, user, payload)


def save_user_settings(db: Session, user: User, payload: UserPatch) -> dict:
    """Общая реализация сохранения настроек: используется и Mini App (PATCH /api/me), и ботом (/internal/study/settings)."""
    changes = payload.model_dump(exclude_unset=True)
    new_address = changes.get("home_address", user.home_address)
    new_mode = changes.get("travel_mode", user.travel_mode)
    if "home_address" in changes and not new_address and new_address != user.home_address:
        raise HTTPException(422, "Укажите домашний адрес с номером дома")
    point = estimates = route_error = None
    if new_address and ("home_address" in changes or "travel_mode" in changes):
        rows = db.query(EstimatedRoute).filter_by(user_id=user.id).all()
        fresh = {r.campus_key for r in rows} == set(CAMPUSES) and all(
            r.provider == "Geoapify" and r.address == new_address and r.travel_mode == new_mode for r in rows)
        if not fresh:  # нет актуальных расчётов
            recent = db.query(RouteAttempt).filter(RouteAttempt.user_id == user.id,
                RouteAttempt.attempted_at >= datetime.utcnow() - timedelta(hours=1)).count()
            if recent >= settings.geoapify_user_hourly_limit:
                route_error = "Достигнут часовой лимит пересчёта маршрутов; попробуйте позже"
            else:
                db.add(RouteAttempt(user_id=user.id))
                try:
                    point, estimates = estimate_all(new_address, new_mode)
                except RouteUnavailable as exc:
                    logger.warning("Не удалось рассчитать маршруты пользователя %s: %s", user.id, route_error_text(exc))
                    route_error = route_error_text(exc)
    try:
        for key, value in changes.items():
            setattr(user, key, value)
        if estimates is not None:
            for campus_key, minutes in estimates.items():
                matches = db.query(EstimatedRoute).filter_by(user_id=user.id, campus_key=campus_key).all()
                if not matches:
                    matches = [EstimatedRoute(user_id=user.id, campus_key=campus_key)]
                    db.add(matches[0])
                for row in matches:
                    row.minutes, row.home_lat, row.home_lon = minutes, point[0], point[1]
                    row.address, row.travel_mode, row.provider = new_address, new_mode, "Geoapify"
                    row.calculated_at = datetime.utcnow()
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(user)
    return {"ok": True, "routes_updated": estimates is not None, "routes_error": route_error}


@app.get("/api/me/estimated-routes")
def get_estimated_routes(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(EstimatedRoute).filter_by(user_id=user.id).order_by(EstimatedRoute.calculated_at.desc(), EstimatedRoute.id.desc()).all()
    rows = list({row.campus_key: row for row in reversed(rows)}.values())
    return [{"campus_key": row.campus_key, "minutes": row.minutes, "address": row.address,
             "travel_mode": row.travel_mode, "source": row.provider} for row in rows]

@app.get("/api/lessons")
def get_lessons(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(Lesson).filter_by(user_id=user.id).order_by(Lesson.weekday, Lesson.start_time).all()
    return [{"id":x.id,"subject":x.subject,"type":x.lesson_type,"weekday":x.weekday,"start":x.start_time,"end":x.end_time,"room":x.room,"campus":x.campus,"teacher":x.teacher,"week_parity":x.week_parity,"notes":x.notes,"manually_edited":x.manually_edited} for x in rows]

@app.post("/api/lessons")
def add_lesson(payload: LessonIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if payload.start_time >= payload.end_time:
        raise HTTPException(400, "Время начала должно быть раньше времени окончания")
    row = Lesson(user_id=user.id, subject=payload.subject, lesson_type=payload.lesson_type, weekday=payload.weekday,
                 start_time=payload.start_time, end_time=payload.end_time, room=payload.room, campus=payload.campus,
                 teacher=payload.teacher, week_parity=payload.week_parity, notes=payload.notes, manually_edited=True)
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"ok":True}

@app.put("/api/lessons/{lesson_id}")
def update_lesson(lesson_id: int, payload: LessonIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if payload.start_time >= payload.end_time:
        raise HTTPException(400, "Время начала должно быть раньше времени окончания")
    row = db.query(Lesson).filter_by(id=lesson_id, user_id=user.id).first()
    if row is None:
        raise HTTPException(404, "Занятие не найдено")
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    row.manually_edited = True
    db.commit()
    return {"ok": True, "id": row.id}

@app.delete("/api/lessons/{lesson_id}")
def delete_lesson(lesson_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(Lesson).filter_by(id=lesson_id, user_id=user.id).first()
    if not row: raise HTTPException(404, "Занятие не найдено")
    db.query(ScheduleSuggestion).filter_by(lesson_id=lesson_id, user_id=user.id).delete()
    db.delete(row); db.commit()
    return {"ok":True}


@app.get("/api/schedule-suggestions")
def get_schedule_suggestions(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(ScheduleSuggestion).filter_by(user_id=user.id, status="pending").all()
    return [{"id": row.id, "lesson_id": row.lesson_id, "proposed_room": row.proposed_room,
             "proposed_start_time": row.proposed_start_time, "proposed_end_time": row.proposed_end_time,
             "source_message_id": row.source_message_id} for row in rows]


@app.post("/api/schedule-suggestions/{suggestion_id}/apply")
def apply_schedule_suggestion(suggestion_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(ScheduleSuggestion).filter_by(id=suggestion_id, user_id=user.id, status="pending").first()
    if row is None:
        raise HTTPException(404, "Предложение не найдено")
    lesson = db.query(Lesson).filter_by(id=row.lesson_id, user_id=user.id).first()
    message = db.get(ChatMessage, row.source_message_id)
    if lesson is None or message is None or not db.query(ChatAccess).filter_by(user_id=user.id, chat_id=message.chat_id, enabled=True).first():
        raise HTTPException(403, "Нет доступа к источнику или занятию")
    lesson.room = row.proposed_room
    if row.proposed_start_time and row.proposed_end_time:
        lesson.start_time = row.proposed_start_time
        lesson.end_time = row.proposed_end_time
    lesson.manually_edited = True
    row.status = "applied"
    db.commit()
    return {"ok": True, "lesson_id": lesson.id}


@app.post("/api/schedule-suggestions/{suggestion_id}/dismiss")
def dismiss_schedule_suggestion(suggestion_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(ScheduleSuggestion).filter_by(id=suggestion_id, user_id=user.id, status="pending").first()
    if row is None:
        raise HTTPException(404, "Предложение не найдено")
    row.status = "dismissed"
    db.commit()
    return {"ok": True}


@app.get("/api/week-parity")
def week_parity(day: str = "today"):
    """Чётность недели (odd/even) для фильтрации занятий."""
    target = date.today() + (timedelta(days=1) if day == "tomorrow" else timedelta())
    return {"parity": current_week_parity(target)}


@app.post("/api/lessons/parse")
def parse_lessons(payload: LessonParseIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Спарсить официальное расписание ГУАП по номеру группы.

    Текущие занятия пользователя заменяются спарсенными (replace=True), но только если сайт
    вернул расписание: при ошибке сайта/неверной группе старые данные не трогаются.
    """
    logger.info("[parse_lessons] user_id=%s group=%s", user.id, payload.group_name)
    try:
        saved = save_guap_schedule(db, user, payload.group_name.strip(), replace=True)
        logger.info("[parse_lessons] saved %d lessons for group=%s", len(saved), payload.group_name)
        return {"ok": True, "group": payload.group_name, "count": len(saved), "lessons": saved}
    except Exception as e:
        logger.exception("Ошибка при парсинге расписания для пользователя %s, группа %s: %s",
                         user.id, payload.group_name, e)
        raise HTTPException(500, f"Ошибка при парсинге расписания: {e}")


@app.get("/api/bag-rules")
def get_bag_rules(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return [{"id":x.id,"match_type":x.match_type,"match_value":x.match_value,"items":x.items,"enabled":x.enabled} for x in db.query(BagRule).filter_by(user_id=user.id).all()]

@app.post("/api/bag-rules")
def add_bag_rule(payload: BagRuleIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = BagRule(user_id=user.id, match_type=payload.match_type, match_value=payload.match_value, items=payload.items, enabled=payload.enabled)
    db.add(row); db.commit(); db.refresh(row)
    return {"id":row.id,"ok":True}

@app.put("/api/bag-rules/{rule_id}")
def update_bag_rule(rule_id: int, payload: BagRuleIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(BagRule).filter_by(id=rule_id, user_id=user.id).first()
    if row is None:
        raise HTTPException(404, "Rule not found")
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    db.commit()
    return {"ok": True, "id": row.id}

@app.delete("/api/bag-rules/{rule_id}")
def delete_bag_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(BagRule).filter_by(id=rule_id, user_id=user.id).first()
    if not row: raise HTTPException(404, "Правило не найдено")
    db.delete(row); db.commit()
    return {"ok":True}


@app.get("/api/bag/taken")
def get_bag_taken(day: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(422, "Дата должна быть в формате YYYY-MM-DD")
    return [row.item for row in db.query(BagTaken).filter_by(user_id=user.id, day=day).all()]


@app.put("/api/bag/taken")
def set_bag_taken(payload: dict = Body(), db: Session = Depends(get_db), user: User = Depends(current_user)):
    day, item, taken = str(payload.get("day", "")), str(payload.get("item", "")).strip(), payload.get("taken")
    try:
        date.fromisoformat(day)
    except ValueError:
        raise HTTPException(422, "Дата должна быть в формате YYYY-MM-DD")
    if len(item) < 1 or len(item) > 180 or not isinstance(taken, bool):
        raise HTTPException(422, "Неверная вещь или отметка")
    row = db.query(BagTaken).filter_by(user_id=user.id, day=day, item=item).first()
    if taken and row is None:
        db.add(BagTaken(user_id=user.id, day=day, item=item))
    elif not taken and row is not None:
        db.delete(row)
    db.commit()
    return {"ok": True}

@app.get("/api/weather")
async def weather(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Погода по городу пользователя: берётся из домашнего адреса (до первой запятой)."""
    return await get_weather_forecast(user, db)

@app.get("/api/plan")
async def plan(day: str = "today", db: Session = Depends(get_db), user: User = Depends(current_user)):
    target = date.today() + (timedelta(days=1) if day == "tomorrow" else timedelta())
    result = build_plan(db, user, target, include_window_candidates=True)
    result["windows"] = await refine_windows(result["windows"], user.min_window_minutes or 40)
    if result["departure_time"]:
        result = apply_weather(result, await get_weather_forecast(user, db),
                               travel_mode=user.travel_mode, buffer_minutes=user.weather_buffer_minutes)
    for window in result["windows"][:2]:
        window["places"] = await find_places(window["campus_key"]) if window["campus_key"] and window["available_minutes"] >= 25 else []
    return result

@app.get("/api/windows")
async def windows(day: str = "today", db: Session = Depends(get_db), user: User = Depends(current_user)):
    target = date.today() + (timedelta(days=1) if day == "tomorrow" else timedelta())
    result = build_plan(db, user, target, include_window_candidates=True)["windows"]
    result = await refine_windows(result, user.min_window_minutes or 40)
    for window in result[:2]:
        window["places"] = await find_places(window["campus_key"]) if window["campus_key"] and window["available_minutes"] >= 25 else []
    return result

@app.get("/api/food")
def food(campus_key: str | None = None, available_minutes: int | None = None, threshold: int | None = None):
    """Где поесть рядом с корпусом. Без campus_key — по всем трём корпусам.

    available_minutes задан: окно > порога — заведения, == порога — граничное
    (и заведения, и магазины), < порога — только магазины.
    """
    if campus_key:
        if campus_key not in CAMPUSES:
            raise HTTPException(404, "Неизвестный корпус")
        if available_minutes is not None:
            return {campus_key: window_food_options(campus_key, available_minutes, threshold=threshold)}
        return {campus_key: food_for_campus(campus_key)}
    if available_minutes is not None:
        return {key: window_food_options(key, available_minutes, threshold=threshold) for key in CAMPUSES}
    return {key: food_for_campus(key) for key in CAMPUSES}

@app.post("/api/agent/chat")
async def chat(payload: AgentChatIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return await agent_reply(db, user, payload.message.strip(), payload.chat_ids, payload.detail)

@app.get("/api/agent/chats")
def agent_chats(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(ChatAccess, TelegramChat).join(TelegramChat, ChatAccess.chat_id == TelegramChat.id).filter(ChatAccess.user_id == user.id).all()
    return [{"id": c.id, "telegram_chat_id": c.telegram_chat_id, "title": c.title, "analysis_enabled": c.analysis_enabled,
             "interactive_enabled": c.interactive_enabled, "bot_active": c.bot_active, "access_enabled": a.enabled,
             "role": a.role, "custom_rules": a.custom_rules, "digest_mode": a.digest_mode, "digest_hour": a.digest_hour,
             "external_ai_enabled": (lambda s: s is None or s.external_ai_enabled is not False)(db.query(ChatAISetting).filter_by(chat_id=c.id).first())} for a,c in rows]

def _access(db: Session, user: User, chat_id: int) -> ChatAccess:
    row = db.query(ChatAccess).filter_by(user_id=user.id, chat_id=chat_id, enabled=True).first()
    if not row: raise HTTPException(403, "Нет доступа к этому чату")
    return row

@app.patch("/api/agent/chats/{chat_id}")
def patch_agent_chat(chat_id: int, payload: ChatSettingsIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    access = _access(db, user, chat_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        if key == "external_ai_enabled":
            if access.role not in {"administrator", "creator"}: raise HTTPException(403, "Передачу данных внешнему AI меняет администратор")
            chat_setting = db.query(ChatAISetting).filter_by(chat_id=chat_id).first()
            if not chat_setting: chat_setting = ChatAISetting(chat_id=chat_id); db.add(chat_setting)
            chat_setting.external_ai_enabled = value
        else: setattr(access, key, value)
    db.commit()
    return {"ok": True}

@app.delete("/api/agent/chats/{chat_id}/data")
def delete_agent_chat_data(chat_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    access = _access(db, user, chat_id)
    if access.role not in {"administrator", "creator"}:
        raise HTTPException(403, "Удалить общую историю может только администратор группы")
    message_ids = [x[0] for x in db.query(ChatMessage.id).filter_by(chat_id=chat_id).all()]
    if message_ids:
        db.query(ScheduleSuggestion).filter(ScheduleSuggestion.source_message_id.in_(message_ids)).delete(synchronize_session=False)
        fact_ids = [x[0] for x in db.query(MemoryFact.id).filter(MemoryFact.source_message_id.in_(message_ids)).all()]
        if fact_ids:
            db.query(UserTaskState).filter(UserTaskState.fact_id.in_(fact_ids)).delete(synchronize_session=False)
        db.query(AttachmentPayload).filter(AttachmentPayload.message_id.in_(message_ids)).delete(synchronize_session=False)
        db.query(AnalysisQueue).filter(AnalysisQueue.message_id.in_(message_ids)).delete(synchronize_session=False)
        db.query(MemoryFact).filter(MemoryFact.source_message_id.in_(message_ids)).delete(synchronize_session=False)
    db.query(ChatMessage).filter_by(chat_id=chat_id).delete()
    db.commit()
    return {"ok": True, "deleted_messages": len(message_ids)}

@app.post("/api/agent/chats/{chat_id}/import")
async def import_chat_history(chat_id: int, payload: dict, db: Session = Depends(get_db), user: User = Depends(current_user)):
    access = _access(db, user, chat_id)
    if access.role not in {"administrator", "creator"}: raise HTTPException(403, "Импортировать историю может только администратор")
    chat = db.get(TelegramChat, chat_id)
    messages = payload.get("messages", [])
    if not isinstance(messages, list) or len(messages) > 10000: raise HTTPException(400, "Ожидается Telegram JSON export, не более 10000 сообщений за запрос")
    imported = 0
    for item in messages:
        if item.get("type") not in {None, "message"} or not item.get("id"): continue
        raw_text = item.get("text", "")
        if isinstance(raw_text, list): raw_text = "".join(x if isinstance(x, str) else str(x.get("text", "")) for x in raw_text)
        result = await ingest_message(db, {"chat_id": chat.telegram_chat_id, "message_id": int(item["id"]), "author_id": None,
            "author_name": str(item.get("from", "")), "sent_at": str(item.get("date", datetime.utcnow().isoformat())),
            "reply_to_message_id": item.get("reply_to_message_id"), "content": str(raw_text), "content_type": "import"})
        imported += int(result.get("stored", False))
    return {"ok": True, "imported": imported}

@app.get("/api/agent/search")
async def agent_search(q: str, chat_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not q.strip(): raise HTTPException(400, "Поисковый запрос пуст")
    return await search_messages(db, user, q, [chat_id] if chat_id else None)

@app.get("/api/agent/facts")
def agent_facts(kind: str | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ids = accessible_chat_ids(db, user)
    query = db.query(MemoryFact).filter(MemoryFact.chat_id.in_(ids))
    if kind: query = query.filter_by(kind=kind)
    rows = query.order_by(MemoryFact.created_at.desc()).limit(200).all()
    states = {x.fact_id: x.done for x in db.query(UserTaskState).filter(
        UserTaskState.user_id == user.id, UserTaskState.fact_id.in_([row.id for row in rows])).all()}
    return [{"id": x.id, "chat_id": x.chat_id, "kind": x.kind, "statement": x.statement, "status": x.status,
             "confidence": x.confidence, "assignee": x.assignee, "due_at": x.due_at,
             "done_for_me": states.get(x.id, False)} for x in rows]


@app.put("/api/agent/tasks/{fact_id}/status")
def set_my_task_status(fact_id: int, payload: dict = Body(), db: Session = Depends(get_db), user: User = Depends(current_user)):
    done = payload.get("done")
    if not isinstance(done, bool):
        raise HTTPException(422, "Укажите done: true или false")
    fact = db.query(MemoryFact).filter_by(id=fact_id, kind="task").first()
    if fact is None or fact.chat_id not in accessible_chat_ids(db, user):
        raise HTTPException(404, "Задача не найдена")
    state = db.query(UserTaskState).filter_by(user_id=user.id, fact_id=fact_id).first()
    if state is None:
        state = UserTaskState(user_id=user.id, fact_id=fact_id)
        db.add(state)
    state.done = done
    db.commit()
    return {"ok": True, "done": done}

@app.get("/api/agent/monitors")
def monitors(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return [{"id": x.id, "chat_id": x.chat_id, "query": x.query, "priority": x.priority, "cooldown_minutes": x.cooldown_minutes,
             "enabled": x.enabled, "last_notified_at": x.last_notified_at} for x in db.query(MonitorRule).filter_by(user_id=user.id).all()]

@app.post("/api/agent/monitors")
def add_monitor(payload: MonitorRuleIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if payload.chat_id is not None: _access(db, user, payload.chat_id)
    row = MonitorRule(user_id=user.id, **payload.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, "ok": True}

@app.delete("/api/agent/monitors/{rule_id}")
def delete_monitor(rule_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.query(MonitorRule).filter_by(id=rule_id, user_id=user.id).first()
    if not row: raise HTTPException(404, "Правило не найдено")
    db.delete(row); db.commit()
    return {"ok": True}

@app.get("/api/agent/ai-settings")
def get_ai_settings(db: Session = Depends(get_db), user: User = Depends(current_user)):
    pref = ai_runtime.user_settings(db, user.id); db.commit()
    state = db.query(AIProviderState).filter_by(provider=provider_client.provider_name()).first()
    pending = db.query(AnalysisQueue).count()
    last_errors = db.query(LLMCallLog).filter_by(status="error").order_by(LLMCallLog.created_at.desc()).limit(5).all()
    is_admin = bool(settings.ai_admin_telegram_id and user.telegram_id == settings.ai_admin_telegram_id)
    return {"mode": pref.mode, "ai_enabled": pref.ai_enabled, "provider": provider_client.provider_name(), "is_admin": is_admin,
            "configured": provider_client.configured(), "primary_model": ai_runtime.select_model("complex_rag", "quality", "complex"),
            "background_model": ai_runtime.select_model("background_analysis", "auto"), "embedding_model": settings.ai_embedding_model,
            "provider_suspended_until": state.suspended_until if state else None, "provider_error": state.reason if state else "",
            "usage": ai_runtime.usage_stats(db, user.id), "application_usage": ai_runtime.usage_stats(db) if is_admin else None, "pending_messages": pending,
            "recent_errors": [{"operation": x.operation, "model": x.model, "code": x.error_code, "at": x.created_at} for x in last_errors] if is_admin else []}

@app.patch("/api/agent/ai-settings")
def patch_ai_settings(payload: AISettingsIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    pref = ai_runtime.user_settings(db, user.id)
    for key, value in payload.model_dump(exclude_unset=True).items(): setattr(pref, key, value)
    db.commit()
    return {"ok": True, "mode": pref.mode, "ai_enabled": pref.ai_enabled}

@app.post("/api/agent/ai-settings/reset-provider")
def reset_ai_provider(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not settings.ai_admin_telegram_id or user.telegram_id != settings.ai_admin_telegram_id:
        raise HTTPException(403, "Только администратор AI может сбросить блокировку провайдера")
    ai_runtime.reset_provider(db); db.commit()
    return {"ok": True}

@app.get("/api/agent/usage")
def agent_usage(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(LLMCallLog).filter_by(user_id=user.id).order_by(LLMCallLog.created_at.desc()).limit(100).all()
    return {"summary": ai_runtime.usage_stats(db, user.id), "calls": [{"at": x.created_at, "model": x.model, "operation": x.operation,
        "input_tokens": x.input_tokens, "output_tokens": x.output_tokens, "estimated_cost_rub": x.estimated_cost_rub,
        "duration_ms": x.duration_ms, "status": x.status, "error_code": x.error_code} for x in rows]}

def _verify_internal(token: str | None):
    expected = settings.internal_api_token or settings.app_secret
    if (not expected or expected in {"change-me", "change-this-to-a-long-random-secret", "replace-with-a-long-random-value"}
            or not token or not hmac.compare_digest(token, expected)):
        raise HTTPException(401, "Invalid internal token")

@app.post("/internal/telegram/message")
async def internal_message(payload: dict, x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    _verify_internal(x_internal_token)
    return await ingest_message(db, payload)

@app.post("/internal/agent/chat")
async def internal_agent_chat(payload: dict, x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    _verify_internal(x_internal_token)
    user = db.query(User).filter_by(telegram_id=int(payload.get("telegram_id", 0))).first()
    if not user: raise HTTPException(404, "Сначала выполните /start")
    message = str(payload.get("message", "")).strip()
    if not message: raise HTTPException(400, "Пустое сообщение")
    return await agent_reply(db, user, message, payload.get("chat_ids") or [], str(payload.get("detail", "normal")))


@app.post("/internal/study/weather")
async def internal_study_weather(payload: dict, x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    _verify_internal(x_internal_token)
    user = db.query(User).filter_by(telegram_id=int(payload.get("telegram_id", 0))).first()
    if user is None:
        raise HTTPException(404, "Профиль не найден")
    return await get_weather_forecast(user, db)


SETTINGS_FIELDS = ("name", "timezone", "home_address", "travel_minutes", "prep_minutes", "buffer_minutes",
                   "weather_buffer_minutes", "travel_mode", "first_notification_time", "evening_reminder_time",
                   "min_window_minutes")


def settings_payload(user: User) -> dict:
    """Настройки пользователя в едином виде: и для Mini App (/api/me), и для бота (/internal/study/settings)."""
    data = {key: getattr(user, key) for key in SETTINGS_FIELDS}
    data["telegram_id"] = user.telegram_id
    return data


@app.post("/internal/study/settings")
def internal_study_settings(payload: dict, x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    """Чтение и изменение настроек из чата Telegram. Изменения сразу видны в личном кабинете Mini App."""
    _verify_internal(x_internal_token)
    user = db.query(User).filter_by(telegram_id=int(payload.get("telegram_id", 0))).first()
    if user is None:
        raise HTTPException(404, "Профиль не найден")
    changes = payload.get("changes") or {}
    if not isinstance(changes, dict):
        raise HTTPException(400, "changes должен быть объектом")
    unknown = set(changes) - set(SETTINGS_FIELDS)
    if unknown:
        raise HTTPException(400, f"Неизвестные настройки: {', '.join(sorted(unknown))}")
    if not changes:
        return {"ok": True, "settings": settings_payload(user), "routes_updated": False, "routes_error": None}
    try:
        patch = UserPatch(**changes)
    except Exception as exc:
        detail = getattr(exc, "errors", lambda: [])()
        message = detail[0]["msg"].removeprefix("Value error, ") if detail else str(exc)
        raise HTTPException(422, message) from exc
    result = save_user_settings(db, user, patch)
    return {**result, "settings": settings_payload(user)}


@app.post("/internal/agent/settings")
def internal_agent_settings(payload: dict, x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    _verify_internal(x_internal_token)
    user = db.query(User).filter_by(telegram_id=int(payload.get("telegram_id", 0))).first()
    if not user: raise HTTPException(404, "Сначала выполните /start")
    pref = ai_runtime.user_settings(db, user.id)
    mode = payload.get("mode")
    if mode is not None:
        if mode not in {"economy", "auto", "quality"}: raise HTTPException(400, "Режим: economy, auto или quality")
        pref.mode = mode
    if "ai_enabled" in payload: pref.ai_enabled = bool(payload["ai_enabled"])
    db.commit()
    return {"mode": pref.mode, "ai_enabled": pref.ai_enabled, "provider": provider_client.provider_name(),
            "primary_model": ai_runtime.select_model("complex_rag", pref.mode, "complex"), "background_model": ai_runtime.select_model("background_analysis", pref.mode)}

@app.post("/internal/analysis/run")
async def internal_analysis_run(x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    _verify_internal(x_internal_token)
    return await process_analysis_queue(db)

@app.post("/internal/maintenance")
def internal_maintenance(x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    _verify_internal(x_internal_token)
    return {"ok": True, "expired_messages_deleted": purge_expired(db, settings.message_retention_days)}
