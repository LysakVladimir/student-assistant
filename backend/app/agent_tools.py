"""Validated, user-scoped deterministic tools for authenticated agent requests."""
from datetime import date, timedelta
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .models import BagRule, EstimatedRoute, User, Lesson, MemoryFact, UserTaskState
from .schemas import BagRuleIn, UserPatch
from .services import build_plan, get_weather_forecast
from .places import find_places
from .memory import accessible_chat_ids, search_messages
from campus_catalog import CAMPUSES

TOOL_NAMES = ("get_plan", "get_weather", "estimate_route", "find_places", "add_bag_rule", "set_setting",
              "get_schedule", "update_lesson", "get_tasks", "set_task_status", "get_group_context")
TOOLS = [{"type": "function", "function": {"name": name, "description": description,
          "parameters": {"type": "object", "properties": properties, "additionalProperties": False}}} for name, description, properties in (
    ("get_plan", "Get the authenticated student's plan", {"day": {"type": "string", "enum": ["today", "tomorrow"]}}),
    ("get_weather", "Get weather for the authenticated student", {}),
    ("estimate_route", "Get the saved Geoapify route estimate to a GUAP campus", {"campus_key": {"type": "string", "enum": list(CAMPUSES)}}),
    ("find_places", "Find named OpenStreetMap places near a GUAP campus", {"campus_key": {"type": "string", "enum": list(CAMPUSES)}}),
    ("add_bag_rule", "Add a bag rule after the user explicitly asks", {"match_type": {"type": "string", "enum": ["always", "type", "keyword"]}, "match_value": {"type": "string"}, "items": {"type": "string"}}),
    ("set_setting", "Change one allowed numeric setting after the user explicitly asks", {"name": {"type": "string", "enum": ["travel_minutes", "prep_minutes", "buffer_minutes", "weather_buffer_minutes", "min_window_minutes"]}, "value": {"type": "integer"}}),
    ("get_schedule", "Read the current student's lessons for a weekday", {"weekday": {"type": "integer", "minimum": 0, "maximum": 6}}),
    ("update_lesson", "Change the room of an owned lesson only after an explicit user request", {"lesson_id": {"type": "integer"}, "room": {"type": "string"}}),
    ("get_tasks", "Read tasks from chats available to this student", {}),
    ("set_task_status", "Mark an accessible task done for this student after an explicit request", {"fact_id": {"type": "integer"}, "done": {"type": "boolean"}}),
    ("get_group_context", "Search accessible group messages", {"query": {"type": "string"}}),
)]


async def execute_tool(db: Session, user: User, name: str, args: dict, *, user_message: str) -> dict:
    if name not in TOOL_NAMES or not isinstance(args, dict):
        return {"error": "unknown_tool"}
    if name == "get_plan":
        if set(args) - {"day"} or args.get("day", "today") not in {"today", "tomorrow"}:
            return {"error": "invalid_arguments"}
        day = date.today() + timedelta(days=args.get("day") == "tomorrow")
        return build_plan(db, user, day)
    if name == "get_weather":
        return await get_weather_forecast(user, db) if not args else {"error": "invalid_arguments"}
    if name == "estimate_route":
        key = args.get("campus_key")
        if set(args) != {"campus_key"} or key not in CAMPUSES:
            return {"error": "invalid_arguments"}
        row = db.query(EstimatedRoute).filter_by(user_id=user.id, campus_key=key, address=user.home_address,
                                                  travel_mode=user.travel_mode, provider="Geoapify").first()
        return {"campus": CAMPUSES[key]["name"], "minutes": row.minutes if row else None,
                "source": "Geoapify" if row else "unavailable"}
    if name == "find_places":
        key = args.get("campus_key")
        return {"places": await find_places(key)} if set(args) == {"campus_key"} and key in CAMPUSES else {"error": "invalid_arguments"}
    if name == "get_schedule":
        if set(args) != {"weekday"} or type(args["weekday"]) is not int or not 0 <= args["weekday"] <= 6:
            return {"error": "invalid_arguments"}
        rows = db.query(Lesson).filter_by(user_id=user.id, weekday=args["weekday"], active=True).order_by(Lesson.start_time).all()
        return {"lessons": [{"id": row.id, "subject": row.subject, "start": row.start_time,
                             "end": row.end_time, "room": row.room, "campus": row.campus,
                             "teacher": row.teacher, "week_parity": row.week_parity} for row in rows]}
    if name == "update_lesson":
        room = args.get("room")
        lesson_id = args.get("lesson_id")
        if (set(args) != {"lesson_id", "room"} or type(lesson_id) is not int or not isinstance(room, str)
                or not 1 <= len(room.strip()) <= 80 or room.lower() not in user_message.lower()
                or not any(word in user_message.lower() for word in ("измени", "перенеси", "поменяй"))):
            return {"error": "explicit_user_request_or_valid_room_required"}
        row = db.query(Lesson).filter_by(id=lesson_id, user_id=user.id).first()
        if row is None:
            return {"error": "lesson_not_found"}
        row.room = room.strip()
        row.manually_edited = True
        db.commit()
        return {"ok": True, "lesson_id": row.id, "room": row.room}
    if name == "get_tasks":
        if args:
            return {"error": "invalid_arguments"}
        ids = accessible_chat_ids(db, user)
        rows = db.query(MemoryFact).filter(MemoryFact.chat_id.in_(ids), MemoryFact.kind == "task").order_by(
            MemoryFact.created_at.desc()).limit(30).all()
        states = {item.fact_id: item.done for item in db.query(UserTaskState).filter(
            UserTaskState.user_id == user.id, UserTaskState.fact_id.in_([row.id for row in rows])).all()}
        return {"tasks": [{"id": row.id, "statement": row.statement, "status": row.status,
                           "due_at": row.due_at.isoformat() if row.due_at else None,
                           "done_for_me": states.get(row.id, False)} for row in rows]}
    if name == "set_task_status":
        if (set(args) != {"fact_id", "done"} or type(args["fact_id"]) is not int or type(args["done"]) is not bool
                or not any(word in user_message.lower() for word in ("отметь", "заверши", "выполн", "верни задачу"))):
            return {"error": "explicit_user_request_required"}
        fact = db.query(MemoryFact).filter_by(id=args["fact_id"], kind="task").first()
        if fact is None or fact.chat_id not in accessible_chat_ids(db, user):
            return {"error": "task_not_found"}
        state = db.query(UserTaskState).filter_by(user_id=user.id, fact_id=fact.id).first()
        if state is None:
            state = UserTaskState(user_id=user.id, fact_id=fact.id)
            db.add(state)
        state.done = args["done"]
        db.commit()
        return {"ok": True, "fact_id": fact.id, "done": state.done}
    if name == "get_group_context":
        query = args.get("query")
        if set(args) != {"query"} or not isinstance(query, str) or not 1 <= len(query.strip()) <= 200:
            return {"error": "invalid_arguments"}
        return {"sources": await search_messages(db, user, query.strip(), None, limit=5)}
    if name == "add_bag_rule":
        if not any(word in user_message.lower() for word in ("добав", "создай", "запиши")) or "правил" not in user_message.lower():
            return {"error": "explicit_user_request_required"}
        try:
            rule = BagRuleIn.model_validate(args)
        except ValidationError:
            return {"error": "invalid_arguments"}
        row = BagRule(user_id=user.id, **rule.model_dump())
        db.add(row); db.commit(); db.refresh(row)
        return {"ok": True, "id": row.id}
    if not any(word in user_message.lower() for word in ("установ", "измени", "постав", "задай")):
        return {"error": "explicit_user_request_required"}
    if (set(args) != {"name", "value"} or args["name"] not in {"travel_minutes", "prep_minutes", "buffer_minutes", "weather_buffer_minutes", "min_window_minutes"}
            or type(args["value"]) is not int):
        return {"error": "invalid_arguments"}
    try:
        UserPatch.model_validate({args["name"]: args["value"]})
    except ValidationError:
        return {"error": "invalid_arguments"}
    setattr(user, args["name"], args["value"])
    db.commit()
    return {"ok": True, "name": args["name"], "value": args["value"]}
