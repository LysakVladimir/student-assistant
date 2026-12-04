from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))
from notification_schedule import second_due, first_due, is_due, format_first, format_second


def test_second_notification_exact_formula_and_current_time():
    lesson = SimpleNamespace(start_time="13:00")
    due = second_due(lesson, 60, 20, date(2026, 12, 7), "Europe/Moscow")
    assert due.strftime("%H:%M") == "11:10"
    assert is_due(due, due.astimezone(timezone.utc))
    text = format_second(lesson, "Campus", due, 75)
    assert "75" in text and "11:10" in text
    assert second_due(lesson, 60, 20, date(2026, 12, 7), "Europe/Moscow") == due
    unavailable = format_second(lesson, "Campus", due, None)
    assert "75" not in unavailable and "не удалось" in unavailable


def test_first_summary_uses_estimate_without_mixing_prep():
    user = SimpleNamespace(buffer_minutes=20, prep_minutes=15)
    lesson = SimpleNamespace(start_time="13:00")
    text = format_first("Расписание и рюкзак", lesson, "Campus", 60, user)
    assert "11:10" in text and "60" in text and "15" in text
    assert "Предположительно" in text and "Более точное" in text
    assert first_due(SimpleNamespace(first_notification_time="07:30", timezone="Europe/Moscow"), date(2026, 12, 7)).strftime("%H:%M") == "07:30"
import os
import subprocess


def test_persistent_delivery_and_location_scenarios(tmp_path):
    database = tmp_path / "bot-notifications.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    env["TELEGRAM_BOT_TOKEN"] = "123456:TEST"
    script = r'''
import asyncio
from datetime import datetime, timezone
from unittest.mock import patch
from app_models import Base, User, Lesson, EstimatedRoute, AgentNotification
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    u = User(telegram_id=123, name="Test", home_address="Test 1", travel_mode="personal", first_notification_time="07:00", buffer_minutes=20)
    db.add(u); db.commit(); db.refresh(u)
    db.add(Lesson(user_id=u.id, subject="Math", weekday=0, start_time="13:00", end_time="14:30", room="Б. Морская 67", campus="", week_parity="both"))
    db.add(EstimatedRoute(user_id=u.id, campus_key="morskaya", minutes=60, home_lat=59.9, home_lon=30.3, address="Test 1", travel_mode="personal", provider="Geoapify"))
    db.commit()
class FakeBot:
    def __init__(self): self.messages=[]
    async def send_message(self, user, text, **kwargs): self.messages.append((user,text))
bot=FakeBot()
async def check():
    first=datetime(2026,12,7,4,0,tzinfo=timezone.utc)
    second=datetime(2026,12,7,8,0,tzinfo=timezone.utc)
    await main.send_study_notifications(bot,first)
    await main.send_study_notifications(bot,first)
    assert len(bot.messages)==1 and "Math" in bot.messages[0][1] and "11:10" in bot.messages[0][1]
    with main.Session() as db:
        changed=db.query(User).filter_by(telegram_id=123).one()
        changed.buffer_minutes=30; db.commit()
    with main.Session() as db:
        other=User(telegram_id=456, name="Other", home_address="Other 1", travel_mode="personal", first_notification_time="07:00", buffer_minutes=30)
        db.add(other); db.commit(); db.refresh(other)
        db.add(Lesson(user_id=other.id, subject="Physics", weekday=0, start_time="13:00", end_time="14:30", room="Б. Морская 67", campus="", week_parity="both"))
        db.add(EstimatedRoute(user_id=other.id, campus_key="morskaya", minutes=60, home_lat=59.9, home_lon=30.3, address="Other 1", travel_mode="personal", provider="Geoapify"))
        db.commit()
    from datetime import timedelta
    main.RECENT_LOCATIONS[456]=((59.9,30.3),datetime.utcnow()-timedelta(minutes=16))
    main.RECENT_LOCATIONS[123]=((59.9,30.3),datetime.utcnow())
    with patch.object(main,"route_minutes",return_value=75):
        await main.send_study_notifications(bot,second)
    assert len(bot.messages)==3
    assert any(user==123 and "75" in text and "11:00" in text for user,text in bot.messages)
    assert any(user==456 and "не удалось" in text and "75" not in text for user,text in bot.messages)
    await main.send_study_notifications(bot,second)
    assert len(bot.messages)==3
    with main.Session() as db:
        assert db.query(AgentNotification).count()==3
asyncio.run(check())
'''
    result = subprocess.run([sys.executable, "-c", script], env=env, cwd=Path(__file__).resolve().parents[1] / "bot", capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    restart_script = r"""
import asyncio
from datetime import datetime, timezone
import main
class FakeBot:
    def __init__(self): self.messages=[]
    async def send_message(self, user, text, **kwargs): self.messages.append((user,text))
bot=FakeBot()
asyncio.run(main.send_study_notifications(bot,datetime(2026,12,7,8,0,tzinfo=timezone.utc)))
assert bot.messages==[]
"""
    restarted = subprocess.run([sys.executable, "-c", restart_script], env=env, cwd=Path(__file__).resolve().parents[1] / "bot", capture_output=True, text=True)
    assert restarted.returncode == 0, restarted.stderr

