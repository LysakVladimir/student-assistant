import asyncio, base64, json, logging, os, sys
from io import BytesIO
from pathlib import Path
from datetime import date, timedelta
from datetime import datetime, timezone
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo, ChatMemberUpdated,
                           ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, LinkPreviewOptions)
import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app_models import User, Lesson, BagRule, TelegramChat, ChatAccess, AgentNotification, EstimatedRoute
from plan import plan_text, find_route_target, NO_LESSONS_TEXT, DAYS, estimated_minutes as _estimate
from geo import CAMPUSES, campus_point, distance_m, is_in_spb, resolve_campus
from route_service import RouteUnavailable, route_minutes, format_travel_time
from notifications import is_first_notification_due, local_now, parse_hhmm
from notification_schedule import first_lesson, first_due, second_due, leave_time, is_due, format_first, format_second, user_zone
from settings_parse import (
    SETTINGS_FIELDS, TRANSPORT_LABELS, TRANSPORT_ALIASES, settings_text, parse_setting,
)
from message_routing import is_bot_addressed, strip_bot_mention, telegram_plain_text

# При запуске без Docker читаем тот же .env из корня проекта, что и backend (в Docker переменные приходят из compose).
ROOT_DIR = Path(__file__).resolve().parent.parent
if not (ROOT_DIR / "campus_catalog.py").exists():
    ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")
load_dotenv(Path(__file__).resolve().parent / ".env")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("studypilot.bot")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
# Тот же файл SQLite, что и у backend, если DATABASE_URL не задан.
DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{(ROOT_DIR / 'data' / 'studypilot.db').as_posix()}"
if DATABASE_URL.startswith("sqlite:///"):
    Path(DATABASE_URL.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
INTERNAL_TOKEN = os.getenv("INTERNAL_API_TOKEN") or os.getenv("APP_SECRET", "")
MAX_ATTACHMENT_BYTES = int(os.getenv("MAX_ATTACHMENT_BYTES", "10485760"))
AI_ADMIN_TELEGRAM_ID = int(os.getenv("AI_ADMIN_TELEGRAM_ID", "0") or 0)
if not TOKEN or TOKEN.startswith("CHANGE_ME") or TOKEN in ("replace_me", "your_bot_token"):
    raise RuntimeError("Задайте TELEGRAM_BOT_TOKEN в .env (токен из @BotFather)")
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=1800)
Session = sessionmaker(bind=engine)
router = Router()

ROUTE_TIMEOUT_SECONDS = int(os.getenv("ROUTE_TIMEOUT_SECONDS", "150"))
ROUTE_STATE_TTL = timedelta(minutes=30)
ROUTE_STATE: dict[int, dict] = {}  # telegram_id -> {"campus": ключ|None, "point": (lat, lon)|None, "expires": datetime}
ROUTE_LOCK = asyncio.Lock()  # один браузер за раз


def ensure_schema() -> None:
    """Создаёт таблицы и догоняет аддитивные колонки.

    create_all не меняет существующие таблицы, поэтому на старой БД новая колонка
    (например lessons.teacher) иначе дала бы «no such column» при первом же запросе.
    """
    from app_models import Base
    from sqlalchemy import inspect, text
    Base.metadata.create_all(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("lessons")}
    if "teacher" not in columns:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE lessons ADD COLUMN teacher VARCHAR(180) NOT NULL DEFAULT ''"))
    # Старые записи ГУАП: room = "52-35 (Б. Морская 67)", campus = "Кафедра 41".
    # Раскладываем на аудиторию и канонический корпус, кафедру уводим в notes.
    if {"room", "campus", "notes"} <= columns:
        from campus_catalog import split_location
        with engine.begin() as connection:
            rows = connection.execute(text("SELECT id, room, campus, notes FROM lessons")).fetchall()
            for lesson_id, room, campus, notes in rows:
                room, campus = room or "", campus or ""
                if "(" not in room and "кафедр" not in campus.lower():
                    continue
                new_room, new_campus = split_location(room)
                if not new_room and not new_campus:
                    continue
                new_notes = notes or ""
                if campus.strip() and "кафедра" not in new_notes.lower():
                    new_notes = (new_notes + ("; " if new_notes else "") + "кафедра: " + campus.strip())[:4000]
                connection.execute(
                    text("UPDATE lessons SET room=:room, campus=:campus, notes=:notes WHERE id=:id"),
                    {"room": new_room[:80], "campus": new_campus[:180], "notes": new_notes, "id": lesson_id},
                )


def ensure_user(db, tg_user) -> User:
    user = db.query(User).filter_by(telegram_id=tg_user.id).first()
    if not user:
        user = User(telegram_id=tg_user.id, name=tg_user.full_name or "Студент")
        db.add(user); db.commit(); db.refresh(user)
    return user

async def backend_post(path: str, payload: dict, *, timeout: int = 45) -> dict:
    if not INTERNAL_TOKEN or INTERNAL_TOKEN in {"change-me", "change-this-to-a-long-random-secret", "replace-with-a-long-random-value"}:
        raise RuntimeError("Задайте безопасный APP_SECRET или INTERNAL_API_TOKEN")
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(API_BASE_URL + path, headers={"X-Internal-Token": INTERNAL_TOKEN}, json=payload)
        response.raise_for_status()
        return response.json()

@router.message(CommandStart())
async def start(message: Message):
    with Session() as db:
        ensure_user(db, message.from_user)
    rows = []
    # Telegram принимает Web App кнопку только с https-адресом; с заглушкой/localhost /start падает с BUTTON_URL_INVALID.
    if WEBAPP_URL.startswith("https://") and "example" not in WEBAPP_URL and "localhost" not in WEBAPP_URL:
        rows.append([InlineKeyboardButton(text="Открыть StudyPilot", web_app=WebAppInfo(url=WEBAPP_URL))])
    else:
        log.warning("WEBAPP_URL не задан или не https — кнопка Mini App не показывается")
    rows.append([InlineKeyboardButton(text="План на сегодня", callback_data="today"),
                 InlineKeyboardButton(text="План на завтра", callback_data="tomorrow")])
    rows.append([InlineKeyboardButton(text="🗺 Построить маршрут до пары", callback_data="route_start")])
    keyboard = InlineKeyboardMarkup(inline_keyboard=rows)
    await message.answer("Привет! Я StudyPilot — помогу подготовиться к учебному дню.\n\nДобавь расписание и правила рюкзака в Mini App.", reply_markup=keyboard)

@router.callback_query(F.data.in_({"today", "tomorrow"}))
async def plan_callback(call: CallbackQuery):
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=call.from_user.id).first()
        if not user:
            user = User(telegram_id=call.from_user.id, name=call.from_user.full_name or "Студент")
            db.add(user); db.commit()
        text = plan_text(db, user, call.data)
    await call.message.answer(text, reply_markup=route_button())
    await call.answer()

@router.message(Command("help"))
async def help_cmd(message: Message):
    await message.answer("/today — план на сегодня\n/tomorrow — план на завтра\n/bag — список вещей\n/windows — окна между парами\n/weather — прогноз погоды\n/route — маршрут до ближайшей пары (Geoapify)\n/settings — настройки\n/ai — меню AI-агента\n/groups — подключённые группы\n\nВ группе администратор использует /ai_on, /ai_off и /ai_interactive. Открой Mini App кнопкой в /start, чтобы редактировать расписание.")

@router.message(Command("ai"))
async def ai_menu(message: Message):
    await message.answer("🤖 AI-агент\n\nДобавьте бота в группу, отключите Privacy Mode у BotFather и администратором выполните /ai_on. Затем задавайте мне в личном чате вопросы по переписке.\n\n/groups — группы\n/tasks — найденные задачи\n/monitors — правила мониторинга\n/ai_mode — текущий режим\n/ai_mode economy|auto|quality — изменить режим")

@router.message(Command("ai_mode"))
async def ai_mode_cmd(message: Message):
    if message.chat.type != "private": return
    parts = (message.text or "").split(maxsplit=1)
    payload = {"telegram_id": message.from_user.id}
    if len(parts) > 1: payload["mode"] = parts[1].strip().lower()
    try:
        result = await backend_post("/internal/agent/settings", payload)
        labels = {"economy": "экономичный", "auto": "автоматический", "quality": "качественный"}
        await message.answer(f"Режим: {labels.get(result['mode'], result['mode'])}\nПровайдер: {result['provider']}\nОсновная модель: {result['primary_model']}\nФоновая модель: {result['background_model']}\nAI: {'включён' if result['ai_enabled'] else 'выключен'}")
    except httpx.HTTPStatusError as exc:
        await message.answer("Не удалось изменить режим. Используйте: /ai_mode economy, /ai_mode auto или /ai_mode quality.")

@router.message(Command("groups"))
async def groups_cmd(message: Message):
    if message.chat.type != "private": return
    with Session() as db:
        user = ensure_user(db, message.from_user)
        rows = db.query(ChatAccess, TelegramChat).join(TelegramChat, ChatAccess.chat_id == TelegramChat.id).filter(ChatAccess.user_id == user.id, ChatAccess.enabled.is_(True)).all()
        text = "\n".join(f"• {c.title or c.telegram_chat_id}: {'анализ включён' if c.analysis_enabled else 'анализ выключен'}" for _,c in rows)
    await message.answer(text or "Подключённых групп пока нет. Добавьте бота в группу и выполните там /ai_on.")

@router.message(Command("tasks"))
async def tasks_cmd(message: Message):
    if message.chat.type != "private": return
    try:
        result = await backend_post("/internal/agent/chat", {"telegram_id": message.from_user.id, "message": "Какие задачи и поручения мне доступны в подключённых чатах?"})
        await message.answer(result["answer"][:4000])
    except Exception: await message.answer("Не удалось получить задачи. Проверьте backend.")

@router.message(Command("monitors"))
async def monitors_cmd(message: Message):
    await message.answer("Правила мониторинга создаются и отключаются в разделе «AI-агент» Mini App. Можно задать тему, чат, приоритет и защитный интервал между уведомлениями.")

async def require_admin(message: Message):
    member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
    return str(member.status) in {"administrator", "creator", "ChatMemberStatus.ADMINISTRATOR", "ChatMemberStatus.CREATOR"}

@router.message(Command("ai_on"))
async def ai_on(message: Message):
    if message.chat.type not in {"group", "supergroup"}: return await message.answer("Эта команда используется в группе.")
    if not await require_admin(message): return await message.answer("Включить анализ может только администратор группы.")
    with Session() as db:
        user = ensure_user(db, message.from_user)
        chat = db.query(TelegramChat).filter_by(telegram_chat_id=message.chat.id).first()
        if not chat:
            chat = TelegramChat(telegram_chat_id=message.chat.id, title=message.chat.title or "", chat_type=message.chat.type)
            db.add(chat); db.flush()
        chat.title, chat.bot_active, chat.analysis_enabled = message.chat.title or chat.title, True, True
        access = db.query(ChatAccess).filter_by(user_id=user.id, chat_id=chat.id).first()
        if not access: db.add(ChatAccess(user_id=user.id, chat_id=chat.id, role="administrator"))
        else: access.enabled, access.role = True, "administrator"
        db.commit()
    await message.answer("✅ Анализ включён. Бот сохраняет только сообщения, доступные ему с этого момента. Участники уведомлены об обработке. Для обычных сообщений отключите Privacy Mode в BotFather. Режим по умолчанию — пассивный.")

@router.message(Command("ai_join"))
async def ai_join(message: Message):
    if message.chat.type not in {"group", "supergroup"}: return
    with Session() as db:
        chat = db.query(TelegramChat).filter_by(telegram_chat_id=message.chat.id, analysis_enabled=True).first()
        if not chat: return await message.answer("Анализ этой группы ещё не активирован администратором.")
        user = ensure_user(db, message.from_user)
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        role = str(member.status).split(".")[-1].lower()
        access = db.query(ChatAccess).filter_by(user_id=user.id, chat_id=chat.id).first()
        if not access: db.add(ChatAccess(user_id=user.id, chat_id=chat.id, role=role))
        else: access.enabled, access.role = True, role
        db.commit()
    await message.answer("Группа добавлена в ваш список AI-агента. Теперь можно задавать вопросы о ней в личном чате с ботом.")

@router.message(Command("ai_off"))
async def ai_off(message: Message):
    if message.chat.type not in {"group", "supergroup"}: return
    if not await require_admin(message): return await message.answer("Отключить анализ может только администратор группы.")
    with Session() as db:
        chat = db.query(TelegramChat).filter_by(telegram_chat_id=message.chat.id).first()
        if chat: chat.analysis_enabled = False; db.commit()
    await message.answer("⏸ Анализ и сохранение новых сообщений отключены. Ранее сохранённые данные можно удалить в разделе AI-агента.")

@router.message(Command("ai_interactive"))
async def ai_interactive(message: Message):
    if message.chat.type not in {"group", "supergroup"}: return
    if not await require_admin(message): return await message.answer("Режим меняет только администратор группы.")
    arg = (message.text or "").split(maxsplit=1)
    enabled = len(arg) > 1 and arg[1].lower() in {"on", "вкл", "1"}
    with Session() as db:
        chat = db.query(TelegramChat).filter_by(telegram_chat_id=message.chat.id).first()
        if not chat: return await message.answer("Сначала выполните /ai_on.")
        chat.interactive_enabled = enabled; db.commit()
    await message.answer("Интерактивный режим включён." if enabled else "Интерактивный режим выключен; остаётся пассивный анализ.")

@router.my_chat_member()
async def bot_membership(update: ChatMemberUpdated):
    if update.chat.type not in {"group", "supergroup"}: return
    status = str(update.new_chat_member.status)
    active = status not in {"left", "kicked", "ChatMemberStatus.LEFT", "ChatMemberStatus.KICKED"}
    with Session() as db:
        chat = db.query(TelegramChat).filter_by(telegram_chat_id=update.chat.id).first()
        if not chat:
            chat = TelegramChat(telegram_chat_id=update.chat.id, title=update.chat.title or "", chat_type=update.chat.type)
            db.add(chat)
        chat.bot_active = active
        if not active: chat.analysis_enabled = False
        db.commit()

def attachment_info(message: Message):
    if message.voice: return "voice", message.voice.file_id, "voice.ogg", message.voice.mime_type or "audio/ogg", message.voice.file_size or 0
    if message.photo:
        p = message.photo[-1]; return "image", p.file_id, "image.jpg", "image/jpeg", p.file_size or 0
    if message.document: return "document", message.document.file_id, message.document.file_name or "document", message.document.mime_type or "application/octet-stream", message.document.file_size or 0
    return "text", "", "", "", 0

async def ingest_group_message(message: Message, *, addressed: bool = False):
    kind, file_id, file_name, mime, size = attachment_info(message)
    binary = ""
    if file_id and size <= MAX_ATTACHMENT_BYTES:
        try:
            stream = BytesIO(); await message.bot.download(file_id, destination=stream); binary = base64.b64encode(stream.getvalue()).decode()
        except Exception: log.exception("Не удалось скачать вложение %s", file_id)
    low = (message.text or message.caption or "").lower()
    bot_username = os.getenv("TELEGRAM_BOT_USERNAME", "").lower().lstrip("@")
    priority = 10 if addressed or any(x in low for x in ("срочно", "важно", "перенос", "отмен", "дедлайн")) or (bot_username and f"@{bot_username}" in low) else 0
    payload = {"chat_id": message.chat.id, "message_id": message.message_id, "author_id": message.from_user.id if message.from_user else None,
               "author_name": message.from_user.full_name if message.from_user else "", "sent_at": message.date.isoformat(),
               "reply_to_message_id": message.reply_to_message.message_id if message.reply_to_message else None,
               "content": message.text or message.caption or "", "content_type": kind, "file_id": file_id, "file_name": file_name,
               "mime_type": mime, "binary_data": binary, "priority": priority}
    try:
        result = await backend_post("/internal/telegram/message", payload)
        if result.get("notifications"):
            with Session() as db:
                for item in result["notifications"]:
                    user = db.get(User, item["user_id"])
                    if user:
                        prefix = "📅 Предложение по расписанию:" if item.get("kind") == "schedule_suggestion" else "🔔 Совпало правило мониторинга:"
                        await message.bot.send_message(user.telegram_id, f"{prefix}\n{item['message']}")
    except Exception: log.exception("Ошибка сохранения сообщения группы")

@router.edited_message(F.chat.type.in_({"group", "supergroup"}))
async def edited_group_message(message: Message):
    await ingest_group_message(message)

@router.message(F.chat.type.in_({"group", "supergroup"}))
async def group_message(message: Message):
    if (message.text or "").startswith("/"): return
    me = await message.bot.get_me()
    reply_user_id = message.reply_to_message.from_user.id if message.reply_to_message and message.reply_to_message.from_user else None
    addressed = is_bot_addressed(text=message.text or message.caption or "", entities=message.entities or message.caption_entities,
                                 reply_user_id=reply_user_id, bot_id=me.id, username=me.username or "")
    await ingest_group_message(message, addressed=addressed)
    with Session() as db:
        chat = db.query(TelegramChat).filter_by(telegram_chat_id=message.chat.id).first()
        interactive = bool(chat and chat.interactive_enabled)
        chat_db_id = chat.id if chat else None
    if interactive and addressed and message.from_user:
        try:
            user_text = strip_bot_mention(message.text or message.caption or "", me.username or "")
            result = await backend_post("/internal/agent/chat", {"telegram_id": message.from_user.id, "message": user_text, "chat_ids": [chat_db_id]})
            await message.reply(telegram_plain_text(result["answer"])[:4000])
        except Exception:
            log.exception("Ошибка интерактивного агента")
            await message.reply("AI-агент временно недоступен. Сообщение сохранено для анализа.")

async def send_plan(message: Message, day: str):
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=message.from_user.id).first()
        if not user:
            await message.answer("Сначала нажмите /start.")
            return
        telegram_id = user.telegram_id
        text = plan_text(db, user, day)
    weather_line = None
    if day == "today":
        try:
            result = await backend_post("/internal/study/weather", {"telegram_id": telegram_id}, timeout=10)
            weather_line = _weather_line(result)
        except Exception:
            log.warning("Погода для /today недоступна")
    if weather_line:
        text = text + "\n\n" + weather_line
    await message.answer(text, reply_markup=route_button())

@router.message(Command("today"))
async def today(message: Message): await send_plan(message, "today")
@router.message(Command("tomorrow"))
async def tomorrow(message: Message): await send_plan(message, "tomorrow")
@router.message(Command("weather"))
async def weather_command(message: Message):
    try:
        result = await backend_post("/internal/study/weather", {"telegram_id": message.from_user.id})
        if not result.get("available"):
            await message.answer(result.get("message") or "Прогноз сейчас недоступен.")
            return
        current = result.get("current") or {}
        advice = "; ".join(result.get("advice") or [])
        await message.answer(f"Погода: {current.get('label', 'нет описания')}, {current.get('temperature')} °C. {advice}".strip())
    except Exception:
        log.exception("Не удалось получить прогноз для Telegram")
        await message.answer("Прогноз сейчас недоступен. Остальные функции работают.")
@router.message(Command("bag"))
async def bag(message: Message):
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=message.from_user.id).first()
        if not user: return await message.answer("Сначала нажмите /start.")
        text = plan_text(db, user, "today")
        await message.answer(text.split("🎒 Рюкзак:",1)[-1].split("\n\n🪟",1)[0].strip() if "🎒 Рюкзак:" in text else "Добавьте расписание.")
@router.message(Command("windows"))
async def windows(message: Message):
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=message.from_user.id).first()
        if not user: return await message.answer("Сначала нажмите /start.")
        text = plan_text(db, user, "today")
        await message.answer(text.split("🪟 Окна:",1)[-1].split("\n\n⚠️",1)[0].strip() if "🪟 Окна:" in text else "Свободных окон нет.")
def route_button() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🗺 Построить маршрут до пары", callback_data="route_start")]])

def location_keyboard() -> ReplyKeyboardMarkup:
    # Кнопка запроса геопозиции в Telegram существует только в обычной (reply) клавиатуре; inline-кнопки её запросить не могут.
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📍 Отправить мою геопозицию", request_location=True)]],
                               resize_keyboard=True, one_time_keyboard=True, input_field_placeholder="Или отправьте точку через 📎 → Геопозиция")

SNOOZE_MINUTES = 5

def departure_keyboard(day) -> InlineKeyboardMarkup:
    suffix = day.isoformat()
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Выхожу", callback_data=f"departure:leave:{suffix}"),
        InlineKeyboardButton(text=f"Отложить на {SNOOZE_MINUTES} минут", callback_data=f"departure:snooze:{suffix}"),
    ]])

@router.callback_query(F.data.startswith("departure:"))
async def departure_action(call: CallbackQuery):
    try:
        _, action, day = call.data.split(":", 2)
        date.fromisoformat(day)
    except (ValueError, AttributeError):
        return await call.answer("Неверное действие", show_alert=True)
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=call.from_user.id).first()
        note = db.query(AgentNotification).filter_by(dedupe_key=f"study:departure:{user.id}:{day}").first() if user else None
        if note is None:
            return await call.answer("Напоминание больше неактуально", show_alert=True)
        try:
            state = json.loads(note.content)
            leave = datetime.fromisoformat(state["leave"])
        except (ValueError, KeyError, TypeError):
            return await call.answer("Напоминание повреждено", show_alert=True)
        now = datetime.now(user_zone(user.timezone))
        # Отложить можно и повторно; «Выхожу» — из любого активного состояния напоминания.
        if state.get("state") not in {"pending", "snoozed", "snoozed_sent"}:
            return await call.answer("Напоминание уже обработано", show_alert=True)
        if action == "leave":
            state["state"] = "leaving"
            reply = "Хорошей дороги!"
        elif action == "snooze":
            state["state"] = "snoozed"
            state["snooze_until"] = (now + timedelta(minutes=SNOOZE_MINUTES)).isoformat()
            state["snooze_minutes"] = SNOOZE_MINUTES
            reply = f"Напомню ещё раз через {SNOOZE_MINUTES} минут."
        else:
            return await call.answer("Неверное действие", show_alert=True)
        note.content = json.dumps(state)
        db.commit()
    await call.answer(reply)

def campus_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=c["name"], callback_data=f"rc:{key}")] for key, c in CAMPUSES.items()])

def route_state(telegram_id: int) -> dict:
    now = datetime.now()
    for key in [k for k, v in ROUTE_STATE.items() if v["expires"] < now]: ROUTE_STATE.pop(key, None)
    state = ROUTE_STATE.setdefault(telegram_id, {"campus": None, "point": None, "expires": now + ROUTE_STATE_TTL})
    state["expires"] = now + ROUTE_STATE_TTL
    return state

async def begin_route(message: Message, telegram_id: int):
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=telegram_id).first()
        if not user: return await message.answer("Сначала нажмите /start.")
        target = find_route_target(db, user)
        info = None
        if target:
            lesson, key, day = target
            offset = (day - local_now(user.timezone).date()).days
            when = "сегодня" if offset == 0 else "завтра" if offset == 1 else DAYS[day.weekday()].lower()
            info = (key, f"{lesson.subject}, {when} в {lesson.start_time}")
    state = route_state(telegram_id)
    if not info:
        state["campus"], state["point"] = None, None
        return await message.answer("Не удалось определить корпус по расписанию (нет занятий или корпус не указан). Выберите корпус, до которого строить маршрут:", reply_markup=campus_keyboard())
    state["campus"], state["point"] = info[0], None
    await message.answer(f"Ближайшая пара: {info[1]}\nКорпус: {CAMPUSES[info[0]]['name']}\n\nНажмите кнопку ниже, чтобы отправить текущую геопозицию (точка А). Если геопозиция определяется неверно, отправьте точку вручную: 📎 → «Геопозиция» → выберите место на карте.", reply_markup=location_keyboard())

async def run_route(message: Message, telegram_id: int, campus_key: str, point_a):
    ROUTE_STATE.pop(telegram_id, None)
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=telegram_id).first()
        mode = user.travel_mode if user else "public_transport"
    point_b, name = campus_point(campus_key), CAMPUSES[campus_key]["name"]
    if distance_m(point_a, point_b) < 150:
        return await message.answer(f"Вы уже рядом с корпусом «{name}»", reply_markup=ReplyKeyboardRemove())
    label = {"personal": "автомобиль", "public_transport": "общественный транспорт",
             "walking": "пешком"}.get(mode, "общественный транспорт")
    await message.answer(f"Строю маршрут до корпуса «{name}» ({label})…", reply_markup=ReplyKeyboardRemove())
    try:
        async with ROUTE_LOCK:
            minutes = await asyncio.wait_for(asyncio.to_thread(route_minutes, point_a, point_b, mode), timeout=ROUTE_TIMEOUT_SECONDS)
    except (RouteUnavailable, asyncio.TimeoutError) as exc:
        log.warning("Geoapify route unavailable: %s", type(exc).__name__)
        return await message.answer("Не удалось рассчитать маршрут для выбранного транспорта. Проверьте геопозицию или попробуйте позже.")
    await message.answer(f"🗺 Маршрут до корпуса «{name}» ({label})\nВремя в пути: {format_travel_time(minutes)}\n\nРассчитано сейчас от вашей геопозиции, а не взято из сохранённой оценки. Источник: Geoapify / OpenStreetMap.", reply_markup=ReplyKeyboardRemove())

@router.message(Command("route"))
async def route(message: Message):
    if message.chat.type != "private": return await message.answer("Маршрут строится в личном чате с ботом.")
    await begin_route(message, message.from_user.id)

@router.callback_query(F.data == "route_start")
async def route_start_callback(call: CallbackQuery):
    await call.answer()
    await begin_route(call.message, call.from_user.id)

@router.callback_query(F.data.startswith("rc:"))
async def route_campus_callback(call: CallbackQuery):
    await call.answer()
    key = call.data.split(":", 1)[1]
    if key not in CAMPUSES: return
    state = route_state(call.from_user.id)
    state["campus"] = key
    if state["point"]: return await run_route(call.message, call.from_user.id, key, state["point"])
    await call.message.answer(f"Корпус: {CAMPUSES[key]['name']}. Отправьте геопозицию кнопкой ниже или выберите точку вручную: 📎 → «Геопозиция».", reply_markup=location_keyboard())

@router.message(F.chat.type == "private", F.location)
async def route_location(message: Message):
    lat, lon = message.location.latitude, message.location.longitude
    if not is_in_spb(lat, lon):
        return await message.answer(f"⚠️ Эта геопозиция ({lat:.4f}, {lon:.4f}) находится вне Санкт-Петербурга. Возможно, GPS глушат и точка определилась неправильно.\n\nОтправьте точку самостоятельно: 📎 → «Геопозиция» → выберите нужное место на карте → «Отправить выбранную геопозицию». Либо нажмите кнопку ниже, чтобы определить ещё раз.", reply_markup=location_keyboard())
    state = route_state(message.from_user.id)
    state["point"] = (lat, lon)
    key = state["campus"]
    if not key:
        with Session() as db:
            user = db.query(User).filter_by(telegram_id=message.from_user.id).first()
            target = find_route_target(db, user) if user else None
            key = target[1] if target else None
    if not key:
        return await message.answer("Геопозицию получил. Выберите корпус, до которого строить маршрут:", reply_markup=campus_keyboard())
    await run_route(message, message.from_user.id, key, (lat, lon))

@router.message(Command("study_test"))
async def study_test(message: Message):
    """Admin-only preview to the admin's own chat; never writes delivery ledger."""
    if message.chat.type != "private" or not AI_ADMIN_TELEGRAM_ID or message.from_user.id != AI_ADMIN_TELEGRAM_ID:
        return await message.answer("Команда недоступна.")
    kind = (message.text or "").split(maxsplit=1)[-1]
    markup = None
    if kind not in {"first", "second"}:
        return await message.answer("Используйте /study_test first или /study_test second")
    with Session() as db:
        user = db.query(User).filter_by(telegram_id=message.from_user.id).first()
        if not user:
            return await message.answer("Профиль не найден.")
        day = local_now(user.timezone).date()
        lesson = first_lesson(db, user, day)
        if not lesson:
            return await message.answer("Сегодня занятий нет; тестовое уведомление не сформировано.")
        campus_key = resolve_campus(lesson.room, lesson.campus)
        estimate = _estimate(db, user, campus_key) if campus_key else None
        if kind == "first":
            text = plan_text(db, user, target_date=day, include_departure=False)
            if campus_key:
                text = format_first(text, lesson, CAMPUSES[campus_key]["name"], estimate, user)
        else:
            due = second_due(lesson, estimate, user.buffer_minutes, user.prep_minutes, day, user.timezone) if estimate is not None else None
            if due is None:
                return await message.answer("Нет сохранённого предполагаемого маршрута до корпуса первой пары.")
            leave = leave_time(lesson, estimate, user.buffer_minutes, day, user.timezone)
            text = format_second(lesson, CAMPUSES[campus_key]["name"], estimate, leave)
            route_state(user.telegram_id).update(campus=campus_key, point=None)  # геолокация в ответ строит маршрут до этого корпуса
            markup = location_keyboard()
    await message.answer("ТЕСТ (не влияет на планировщик)\n" + text, reply_markup=markup)


async def save_setting(telegram_id: int, field: str, value) -> dict:
    return await backend_post("/internal/study/settings", {"telegram_id": telegram_id, "changes": {field: value}})


@router.message(Command("settings"))
async def settings_cmd(message: Message):
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) == 1:
        try:
            result = await backend_post("/internal/study/settings", {"telegram_id": message.from_user.id})
        except Exception:
            log.exception("Не удалось прочитать настройки из backend")
            await message.answer("Настройки сейчас недоступны. Проверьте, что backend запущен.")
            return
        await message.answer(settings_text(result.get("settings") or {}))
        return
    if len(parts) < 3:
        await message.answer("Формат: /settings <поле> <значение>\nПример: /settings сборы 25")
        return
    try:
        field, value = parse_setting(parts[1], parts[2])
    except ValueError as exc:
        await message.answer(str(exc))
        return
    try:
        result = await save_setting(message.from_user.id, field, value)
    except httpx.HTTPStatusError as exc:
        detail = ""
        try:
            detail = exc.response.json().get("detail") or ""
        except Exception:
            pass
        await message.answer(f"Не удалось сохранить: {detail or 'проверьте значение'}")
        return
    except Exception:
        log.exception("Не удалось сохранить настройку из Telegram")
        await message.answer("Не удалось сохранить настройку. Проверьте, что backend запущен.")
        return
    text = settings_text(result.get("settings") or {})
    if result.get("routes_error"):
        text += f"\n\n⚠️ Время до корпусов не пересчитано: {result['routes_error']}"
    elif result.get("routes_updated"):
        text += "\n\n✅ Время до корпусов пересчитано."
    await message.answer(text)

@router.message()
async def natural_language(message: Message):
    if message.chat.type != "private": return
    try:
        result = await backend_post("/internal/agent/chat", {"telegram_id": message.from_user.id, "message": message.text or ""})
        answer = result["answer"]
        links = [s.get("link") for s in result.get("sources", []) if s.get("link")]
        if links: answer += "\n\nИсточники:\n" + "\n".join(dict.fromkeys(links[:5]))
    except Exception:
        log.exception("Ошибка AI-агента")
        answer = "AI-агент временно недоступен. Проверьте backend и настройку APP_SECRET; команды расписания продолжают работать."
    # Отправка ответа отдельно от вызова backend: сетевой сбой Telegram не должен маскироваться под «AI недоступен».
    try:
        await message.answer(telegram_plain_text(answer)[:4000])
    except Exception:
        log.exception("Не удалось отправить ответ AI-агента")

async def send_due_digests(bot: Bot):
    now = datetime.now()
    with Session() as db:
        rows = db.query(ChatAccess, User, TelegramChat).join(User, ChatAccess.user_id == User.id).join(TelegramChat, ChatAccess.chat_id == TelegramChat.id).filter(ChatAccess.enabled.is_(True), TelegramChat.analysis_enabled.is_(True), ChatAccess.digest_hour == now.hour, ChatAccess.digest_mode.in_(["daily", "weekly"])).all()
        due = [(a,u,c) for a,u,c in rows if a.digest_mode == "daily" or now.weekday() == 0]
    for access, user, chat in due:
        period = now.strftime("%Y-%m-%d") if access.digest_mode == "daily" else now.strftime("%G-W%V")
        key = f"digest:{access.id}:{period}"
        with Session() as db:
            if db.query(AgentNotification).filter_by(dedupe_key=key).first(): continue
            note = AgentNotification(user_id=user.id, dedupe_key=key, kind="digest")
            db.add(note)
            try: db.commit()
            except Exception: db.rollback(); continue
        try:
            prompt = "Сделай краткую ежедневную сводку важных событий, решений, задач и открытых вопросов." if access.digest_mode == "daily" else "Сделай недельную сводку важных событий, решений, задач и открытых вопросов."
            result = await backend_post("/internal/agent/chat", {"telegram_id": user.telegram_id, "message": prompt, "chat_ids": [chat.id], "detail": "brief"})
            await bot.send_message(user.telegram_id, f"🗞 {chat.title}\n\n{result['answer'][:3800]}")
            with Session() as db:
                note = db.query(AgentNotification).filter_by(dedupe_key=key).first()
                if note: note.content, note.sent_at = result["answer"][:4000], datetime.utcnow(); db.commit()
        except Exception: log.exception("Не удалось отправить сводку %s", key)

def _claim_notification(db, user_id, key, kind, content):
    if db.query(AgentNotification).filter_by(dedupe_key=key).first():
        return False
    db.add(AgentNotification(user_id=user_id, dedupe_key=key, kind=kind, content=content))
    try:
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False


def _weather_line(forecast) -> str | None:
    """Одна строка погоды для /today: состояние сейчас и совет. None, если прогноза нет."""
    if not forecast or not forecast.get("available"):
        return None
    current = forecast.get("current") or {}
    label = current.get("label") or "без описания"
    temperature = current.get("temperature")
    temp_text = f"{round(temperature)} °C" if isinstance(temperature, (int, float)) else "температура неизвестна"
    advice = "; ".join((forecast.get("advice") or [])[:2])
    line = f"🌤 Погода: {label}, {temp_text}."
    return f"{line} {advice}." if advice else line


def _wet_weather_at(forecast, target):
    """Return the closest forecast's rain flag, or None when no suitable hour exists."""
    samples = []
    for hour in forecast.get("forecast_hours", forecast.get("hours", [])):
        try:
            when = datetime.fromisoformat(hour["at"])
            distance = abs((when - target.replace(tzinfo=None)).total_seconds())
        except (KeyError, TypeError, ValueError):
            continue
        if distance <= 3 * 3600:
            samples.append((distance, hour))
    if not samples:
        return None
    hour = min(samples, key=lambda item: item[0])[1]
    return (hour.get("precip_prob") or 0) >= 60 or hour.get("icon") in {"🌧️", "⛈️", "🌨️"}


async def _notification_user_ids():
    """Read users in bounded pages and yield to other bot handlers between pages."""
    batch_size = max(1, min(1000, int(os.getenv("NOTIFICATION_USER_BATCH_SIZE", "100"))))
    last_id = 0
    while True:
        with Session() as db:
            ids = [row.id for row in db.query(User.id).filter(User.id > last_id).order_by(User.id).limit(batch_size).all()]
        if not ids:
            return
        for user_id in ids:
            yield user_id
        last_id = ids[-1]
        await asyncio.sleep(0)


async def send_study_notifications(bot: Bot, now_utc=None):
    """Rebuild today's due times from MySQL each tick; persistent dedupe survives restart."""
    from datetime import timezone
    now_utc = now_utc or datetime.now(timezone.utc)
    weather_requests = 0
    weather_limit = max(1, int(os.getenv("WEATHER_CHECKS_PER_TICK", "20")))
    route_refreshes = 0
    route_refresh_limit = max(1, int(os.getenv("ROUTE_REFRESHES_PER_TICK", "5")))
    async for user_id in _notification_user_ids():
        with Session() as db:
            user = db.get(User, user_id)
            local_day = now_utc.astimezone(user_zone(user.timezone)).date()
            tomorrow = local_day + timedelta(days=1)
            evening_time = parse_hhmm(user.evening_reminder_time)
            if evening_time and first_lesson(db, user, tomorrow):
                evening_due = datetime(local_day.year, local_day.month, local_day.day,
                                       *evening_time, tzinfo=user_zone(user.timezone))
                evening_key = f"study:bag_evening:{user.id}:{tomorrow.isoformat()}"
                if is_due(evening_due, now_utc) and not db.query(AgentNotification).filter_by(dedupe_key=evening_key).first():
                    evening_text = "🎒 Вещи на завтра\n\n" + plan_text(db, user, target_date=tomorrow, include_departure=False)
                    tomorrow_lesson = first_lesson(db, user, tomorrow)
                    tomorrow_campus = resolve_campus(tomorrow_lesson.room, tomorrow_lesson.campus)
                    tomorrow_estimate = _estimate(db, user, tomorrow_campus) if tomorrow_campus else None
                    tomorrow_leave = (leave_time(tomorrow_lesson, tomorrow_estimate, user.buffer_minutes,
                                                tomorrow, user.timezone) if tomorrow_estimate is not None else None)
                    if (tomorrow_leave and user.travel_mode in {"walking", "public_transport"}
                            and weather_requests < weather_limit):
                        try:
                            weather_requests += 1
                            forecast = await backend_post("/internal/study/weather", {"telegram_id": user.telegram_id}, timeout=10)
                            if forecast.get("available") and _wet_weather_at(forecast, tomorrow_leave) is True:
                                evening_text += "\n\nПо прогнозу к выходу возможен дождь: положите зонт."
                        except Exception:
                            pass
                    if _claim_notification(db, user.id, evening_key, "study_bag_evening", evening_text):
                        try:
                            await bot.send_message(user.telegram_id, evening_text)
                            note = db.query(AgentNotification).filter_by(dedupe_key=evening_key).first()
                            note.sent_at = datetime.utcnow(); db.commit()
                        except Exception:
                            log.exception("Evening bag reminder failed for user %s", user.id)
            departure_key = f"study:departure:{user.id}:{local_day.isoformat()}"
            departure_note = db.query(AgentNotification).filter_by(dedupe_key=departure_key).first()
            if departure_note:
                try:
                    departure_state = json.loads(departure_note.content)
                except (TypeError, ValueError):
                    departure_state = None
                    log.warning("Invalid departure reminder payload for user %s", user.id)
                # Сначала проверяем состояние: у «pending» нет snooze_until, поэтому
                # обращение к нему до этой проверки давало KeyError в каждом тике.
                if isinstance(departure_state, dict) and departure_state.get("state") == "snoozed":
                    try:
                        now_local = now_utc.astimezone(user_zone(user.timezone))
                        reminder_at = datetime.fromisoformat(departure_state["snooze_until"])
                        leave_at = datetime.fromisoformat(departure_state["leave"])
                        # Отправляем, даже если время выхода уже наступило: пользователь сам отложил напоминание.
                        if reminder_at <= now_local < reminder_at + timedelta(minutes=120):
                            snoozed_for = departure_state.get("snooze_minutes") or SNOOZE_MINUTES
                            text = (f"⏰ Напоминание, отложенное на {snoozed_for} мин. "
                                    f"Пора выходить: время выхода {leave_at:%H:%M}.")
                            await bot.send_message(user.telegram_id, text, reply_markup=departure_keyboard(local_day))
                            departure_state["state"] = "snoozed_sent"
                            departure_state["snoozed_sent_at"] = now_local.isoformat()
                            departure_note.content = json.dumps(departure_state)
                            db.commit()
                    except (KeyError, TypeError, ValueError):
                        log.warning("Invalid departure reminder state for user %s", user.id)
                    except Exception:
                        log.exception("Snoozed departure reminder failed for user %s", user.id)
            for day in (local_day, local_day + timedelta(days=1)):
                lesson = first_lesson(db, user, day)
                if lesson is None:
                    continue
                campus_key = resolve_campus(lesson.room, lesson.campus)
                estimate = _estimate(db, user, campus_key) if campus_key else None
                if (day == local_day and campus_key and estimate is not None
                        and is_due(first_due(user, day), now_utc)
                        and os.getenv("GEOAPIFY_API_KEY", "").strip()
                        and route_refreshes < route_refresh_limit
                        and not db.query(AgentNotification).filter_by(dedupe_key=f"first_plan:{user.id}:{day.isoformat()}").first()
                        and not db.query(AgentNotification).filter_by(dedupe_key=f"study:second:{user.id}:{day.isoformat()}").first()):
                    route_row = db.query(EstimatedRoute).filter_by(user_id=user.id, campus_key=campus_key,
                        address=user.home_address, travel_mode=user.travel_mode, provider="Geoapify").order_by(
                            EstimatedRoute.calculated_at.desc(), EstimatedRoute.id.desc()).first()
                    refresh_key = f"study:route_refresh:{user.id}:{day.isoformat()}"
                    if (route_row and route_row.calculated_at and route_row.calculated_at.date() < day
                            and _claim_notification(db, user.id, refresh_key, "study_route_refresh", "attempted")):
                        route_refreshes += 1
                        try:
                            estimate = await asyncio.to_thread(route_minutes, (route_row.home_lat, route_row.home_lon),
                                                               campus_point(campus_key), user.travel_mode)
                            route_row.minutes = estimate
                            route_row.calculated_at = datetime.utcnow()
                            db.commit()
                        except RouteUnavailable:
                            log.warning("Route refresh unavailable for user %s", user.id)
                base_leave = leave_time(lesson, estimate, user.buffer_minutes, day, user.timezone) if estimate is not None else None
                weather_wet = None
                if (day == local_day and base_leave and user.travel_mode in {"walking", "public_transport"}
                        and user.weather_buffer_minutes > 0):
                    baseline_key = f"study:weather_baseline:{user.id}:{day.isoformat()}"
                    baseline = db.query(AgentNotification).filter_by(dedupe_key=baseline_key).first()
                    baseline_due = base_leave - timedelta(hours=2)
                    if baseline is None and is_due(baseline_due, now_utc, grace_minutes=5) and weather_requests < weather_limit:
                        try:
                            weather_requests += 1
                            forecast = await backend_post("/internal/study/weather", {"telegram_id": user.telegram_id}, timeout=10)
                            wet = _wet_weather_at(forecast, base_leave) if forecast.get("available") else None
                        except Exception:
                            wet = None
                        _claim_notification(db, user.id, baseline_key, "study_weather_baseline", json.dumps({"wet": wet}))
                        baseline = db.query(AgentNotification).filter_by(dedupe_key=baseline_key).first()
                    if baseline:
                        try:
                            weather_wet = json.loads(baseline.content).get("wet")
                        except (ValueError, TypeError):
                            weather_wet = None
                        alert_key = f"study:weather_alert:{user.id}:{day.isoformat()}"
                        alert_due = base_leave - timedelta(hours=1)
                        if (is_due(alert_due, now_utc, grace_minutes=5) and weather_requests < weather_limit
                                and not db.query(AgentNotification).filter_by(dedupe_key=alert_key).first()):
                            try:
                                weather_requests += 1
                                forecast = await backend_post("/internal/study/weather", {"telegram_id": user.telegram_id}, timeout=10)
                                latest = _wet_weather_at(forecast, base_leave) if forecast.get("available") else None
                            except Exception:
                                latest = None
                            if latest is not None and latest != weather_wet:
                                weather_wet = latest
                                revised = base_leave - timedelta(minutes=user.weather_buffer_minutes if latest else 0)
                                message = (f"Прогноз изменился: {'ожидается дождь' if latest else 'дождь больше не ожидается'}. "
                                           f"Новое ориентировочное время выхода: {revised:%H:%M}." +
                                           (" Возьмите зонт." if latest else ""))
                                if _claim_notification(db, user.id, alert_key, "study_weather_alert", json.dumps({"wet": latest, "message": message})):
                                    try:
                                        await bot.send_message(user.telegram_id, message)
                                        note = db.query(AgentNotification).filter_by(dedupe_key=alert_key).first()
                                        note.sent_at = datetime.utcnow(); db.commit()
                                    except Exception:
                                        log.exception("Weather change alert failed for user %s", user.id)
                            else:
                                _claim_notification(db, user.id, alert_key, "study_weather_alert", json.dumps({"wet": weather_wet}))
                        alert = db.query(AgentNotification).filter_by(dedupe_key=alert_key).first()
                        if alert:
                            try:
                                weather_wet = json.loads(alert.content).get("wet")
                            except (ValueError, TypeError):
                                pass
                weather_extra = user.weather_buffer_minutes if weather_wet else 0
                adjusted_leave = base_leave - timedelta(minutes=weather_extra) if base_leave else None
                second_key = f"study:second:{user.id}:{day.isoformat()}"
                first_key = f"first_plan:{user.id}:{day.isoformat()}"
                if (day == local_day and is_due(first_due(user, day), now_utc)
                        and not db.query(AgentNotification).filter_by(dedupe_key=second_key).first()
                        and not db.query(AgentNotification).filter_by(dedupe_key=first_key).first()):
                    text = plan_text(db, user, target_date=day, include_departure=False)
                    if campus_key:
                        text = format_first(text, lesson, CAMPUSES[campus_key]["name"], estimate, user, adjusted_leave)
                        if weather_wet is True:
                            text += f"\nПогода: возможен дождь; выход на {weather_extra} мин. раньше. Возьмите зонт."
                        elif weather_wet is None:
                            text += "\nПогодная поправка не применена: прогноз ко времени выхода ещё не проверен."
                    else:
                        text += "\n\nКорпус первой пары не определён; предварительное время дороги недоступно."
                    key = first_key
                    if _claim_notification(db, user.id, key, "study_first", text):
                        try:
                            await bot.send_message(user.telegram_id, text, reply_markup=location_keyboard())
                            note = db.query(AgentNotification).filter_by(dedupe_key=key).first()
                            note.sent_at = datetime.utcnow(); db.commit()
                        except Exception:
                            log.exception("First study notification failed for user %s", user.id)
                if not campus_key or estimate is None:
                    continue
                due = second_due(lesson, estimate, user.buffer_minutes, user.prep_minutes, day, user.timezone)
                if due is None:
                    continue
                due -= timedelta(minutes=weather_extra)
                leave = adjusted_leave
                alarm_due = leave - timedelta(minutes=5)
                if day == local_day and due < alarm_due and is_due(alarm_due, now_utc) and now_utc < leave.astimezone(timezone.utc):
                    alarm_key = f"study:departure:{user.id}:{day.isoformat()}"
                    state = json.dumps({"state": "pending", "leave": leave.isoformat()})
                    if _claim_notification(db, user.id, alarm_key, "study_departure", state):
                        try:
                            await bot.send_message(user.telegram_id, f"Выходить через 5 минут. Пара в {lesson.start_time}; ориентировочное время выхода {leave:%H:%M}.",
                                                   reply_markup=departure_keyboard(day))
                            note = db.query(AgentNotification).filter_by(dedupe_key=alarm_key).first()
                            note.sent_at = datetime.utcnow(); db.commit()
                        except Exception:
                            log.exception("Departure reminder failed for user %s", user.id)
                if db.query(AgentNotification).filter_by(dedupe_key=f"study:departure:{user.id}:{day.isoformat()}").first():
                    continue
                if not is_due(due, now_utc):
                    continue
                key = second_key
                if db.query(AgentNotification).filter_by(dedupe_key=key).first():
                    continue
                text = format_second(lesson, CAMPUSES[campus_key]["name"], estimate, leave)
                if weather_wet is True:
                    text = text.replace("Обращаем внимание", f"Погода: возможен дождь; запас {weather_extra} мин. уже учтён. Возьмите зонт.\n\nОбращаем внимание")
                elif weather_wet is None:
                    text = text.replace("Обращаем внимание", "Погодная поправка не применена: прогноз ко времени выхода недоступен.\n\nОбращаем внимание")
                # If preparation starts before the configured morning summary, combine
                # both messages at the earlier safe time. Never delay the departure advice.
                summary_due = first_due(user, day)
                combined = summary_due is not None and due < summary_due
                if combined:
                    text = plan_text(db, user, target_date=day, include_departure=False) + "\n\n" + text
                if _claim_notification(db, user.id, key, "study_second", text):
                    try:
                        route_state(user.telegram_id).update(campus=campus_key, point=None)  # геолокация в ответ строит маршрут до этого корпуса
                        await bot.send_message(user.telegram_id, text, reply_markup=location_keyboard())
                        note = db.query(AgentNotification).filter_by(dedupe_key=key).first()
                        note.sent_at = datetime.utcnow(); db.commit()
                        if combined:
                            first_key = f"first_plan:{user.id}:{day.isoformat()}"
                            _claim_notification(db, user.id, first_key, "study_first", text)
                    except Exception:
                        log.exception("Second study notification failed for user %s", user.id)

async def run_maintenance():
    try: await backend_post("/internal/maintenance", {})
    except Exception: log.exception("Ошибка очистки данных по сроку хранения")

async def run_analysis(bot: Bot):
    try:
        result = await backend_post("/internal/analysis/run", {})
        error = result.get("error", "")
        if error in {"InsufficientBalance", "AuthenticationError", "AIBudgetExceeded"} and AI_ADMIN_TELEGRAM_ID:
            key = f"ai-error:{error}:{datetime.now().strftime('%Y-%m-%d-%H')}"
            with Session() as db:
                admin = db.query(User).filter_by(telegram_id=AI_ADMIN_TELEGRAM_ID).first()
                if admin and not db.query(AgentNotification).filter_by(dedupe_key=key).first():
                    db.add(AgentNotification(user_id=admin.id, dedupe_key=key, kind="ai_error", content=error)); db.commit()
                    await bot.send_message(AI_ADMIN_TELEGRAM_ID, "⚠️ Платный AI временно остановлен: исчерпан внешний/внутренний лимит, баланс или ключ недействителен. Сообщения продолжают сохраняться и остаются в очереди.")
    except Exception: log.exception("Ошибка пакетного анализа")

async def _health_handler(reader, writer):
    """Минимальный HTTP-ответ для health-check платформ (Back4app/Render и т.п.)."""
    try:
        await reader.read(1024)
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass

async def start_health_server():
    """Если платформа задала PORT, открываем HTTP-порт для health-check; бот работает через polling."""
    port_raw = os.getenv("PORT", "").strip()
    if not port_raw:
        return None
    server = await asyncio.start_server(_health_handler, "0.0.0.0", int(port_raw))
    log.info("Health server: 0.0.0.0:%s", port_raw)
    return server

async def main():
    ensure_schema()
    await start_health_server()
    bot = Bot(TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    me = await bot.get_me()  # здесь сразу видно, если токен недействителен/отозван (401 Unauthorized)
    log.info("Бот запущен: @%s, БД: %s", me.username, engine.url.render_as_string(hide_password=True))
    await bot.delete_webhook(drop_pending_updates=False)  # иначе polling конфликтует с установленным webhook
    scheduler = AsyncIOScheduler(timezone=os.getenv("DEFAULT_TIMEZONE", "Europe/Moscow"))
    scheduler.add_job(send_due_digests, "cron", minute=5, args=[bot], id="agent_digests", max_instances=1, coalesce=True)
    scheduler.add_job(send_study_notifications, "cron", minute="*", args=[bot], id="study_notifications", max_instances=1, coalesce=True)
    scheduler.add_job(run_analysis, "interval", seconds=max(30, int(os.getenv("AI_BATCH_MAX_WAIT_SECONDS", "90"))), args=[bot], id="agent_batch_analysis", max_instances=1, coalesce=True)
    scheduler.add_job(run_maintenance, "cron", hour=3, minute=20, id="agent_retention", max_instances=1, coalesce=True)
    scheduler.start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
