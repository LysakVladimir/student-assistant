from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bot"))
from notification_schedule import second_due, leave_time, first_due, is_due, format_first, format_second


def test_second_notification_formula_uses_prep_and_current_time():
    lesson = SimpleNamespace(start_time="13:00")
    day, tz = date(2026, 12, 7), "Europe/Moscow"
    leave = leave_time(lesson, 60, 20, day, tz)
    assert leave.strftime("%H:%M") == "11:40"                      # 13:00 - (60 дорога + 20 запас); сборы не учитываются
    due = second_due(lesson, 60, 20, 30, day, tz)
    assert due.strftime("%H:%M") == "11:10"                        # время выхода - 30 мин сборов
    assert second_due(lesson, 60, 20, 0, day, tz) == leave         # без сборов уведомление приходит ровно в момент выхода
    assert second_due(lesson, 60, 20, 45, day, tz).strftime("%H:%M") == "10:55"
    assert is_due(due, due.astimezone(timezone.utc))
    assert format_second(lesson, "Б. Морская, 67", 60, leave) == (
        "Пора собираться в университет!\n\n"
        "🏫 Корпус: Б. Морская, 67. Первая пара: 13:00.\n"
        "⏰ Рекомендуемое время выхода: 11:40.\n"
        "🚌 Примерное время в пути: 1 час.\n\n"
        "Обращаем внимание, что время является примерным. Для получения актуального времени в пути отправьте свою геолокацию"
    )
    assert "Примерное время в пути: 1 час. 11 мин." in format_second(lesson, "Campus", 71, leave_time(lesson, 71, 20, day, tz))


def test_first_summary_uses_estimate_without_mixing_prep():
    user = SimpleNamespace(buffer_minutes=20, prep_minutes=15)
    lesson = SimpleNamespace(start_time="13:00")
    text = format_first("Расписание и рюкзак", lesson, "Campus", 60, user)
    assert "11:40" in text and "60" in text          # 13:00 - (60 + 20 запас)
    assert "сбор" not in text.lower()                  # время на сборы в сводке не участвует
    assert "Предположительно" in text and "геолокацию" in text
    assert first_due(SimpleNamespace(first_notification_time="07:30", timezone="Europe/Moscow"), date(2026, 12, 7)).strftime("%H:%M") == "07:30"


def test_early_preparation_combines_summary_and_prevents_late_duplicate(tmp_path):
    import subprocess
    import os
    database = tmp_path / "early.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    env["TELEGRAM_BOT_TOKEN"] = "123456:TEST"
    script = '''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,EstimatedRoute,AgentNotification
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    user=User(telegram_id=999,home_address="Test 1",travel_mode="personal",first_notification_time="07:00",buffer_minutes=10,prep_minutes=30)
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Early",weekday=0,start_time="08:30",end_time="10:00",room="Б. Морская 67",week_parity="both"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=70,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="personal",provider="Geoapify"))
    db.commit()
class Bot:
    def __init__(self): self.messages=[]
    async def send_message(self,uid,text,**kwargs): self.messages.append(text)
bot=Bot()
async def run():
    await main.send_study_notifications(bot,datetime(2026,12,7,3,40,tzinfo=timezone.utc))
    assert len(bot.messages)==1 and "Early" in bot.messages[0] and "Пора собираться" in bot.messages[0]
    await main.send_study_notifications(bot,datetime(2026,12,7,4,0,tzinfo=timezone.utc))
    assert len(bot.messages)==1
    with main.Session() as db: assert db.query(AgentNotification).count()==2
asyncio.run(run())
'''
    result = subprocess.run([sys.executable, "-c", script], env=env,
                            cwd=Path(__file__).resolve().parents[1] / "bot", capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_evening_bag_reminder_is_once_per_day(tmp_path):
    import subprocess
    import os
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "evening.db").as_posix()
    env["TELEGRAM_BOT_TOKEN"] = "123456:TEST"
    script = '''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,AgentNotification
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    user=User(telegram_id=998,evening_reminder_time="20:00")
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Tuesday class",weekday=1,start_time="09:00",end_time="10:00"))
    db.commit()
class Bot:
    def __init__(self): self.messages=[]
    async def send_message(self,uid,text,**kwargs): self.messages.append(text)
bot=Bot()
async def run():
    now=datetime(2026,12,7,17,0,tzinfo=timezone.utc)
    await main.send_study_notifications(bot,now)
    await main.send_study_notifications(bot,now)
    assert len(bot.messages)==1 and "Вещи на завтра" in bot.messages[0]
    with main.Session() as db: assert db.query(AgentNotification).filter_by(kind="study_bag_evening").count()==1
asyncio.run(run())
'''
    result = subprocess.run([sys.executable, "-c", script], env=env,
                            cwd=Path(__file__).resolve().parents[1] / "bot", capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_evening_bag_includes_umbrella_for_wet_walk(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "evening-wet.db").as_posix()
    env["TELEGRAM_BOT_TOKEN"] = "123456:TEST"
    script = '''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,EstimatedRoute
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    user=User(telegram_id=999,evening_reminder_time="20:00",travel_mode="walking",home_address="Test street 1")
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Tuesday class",weekday=1,start_time="09:00",end_time="10:00",room="Большая Морская, 67"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=30,home_lat=59.0,home_lon=30.0,address=user.home_address,travel_mode="walking"))
    db.commit()
class Bot:
    def __init__(self): self.messages=[]
    async def send_message(self,uid,text,**kwargs): self.messages.append(text)
async def weather(*args,**kwargs):
    return {"available":True,"forecast_hours":[{"at":"2026-12-08T08:20:00","precip_prob":90,"icon":"🌧️"}]}
main.backend_post=weather
bot=Bot()
async def run():
    await main.send_study_notifications(bot,datetime(2026,12,7,17,0,tzinfo=timezone.utc))
    assert len(bot.messages)==1 and "положите зонт" in bot.messages[0]
asyncio.run(run())
'''
    result = subprocess.run([sys.executable, "-c", script], env=env,
                            cwd=Path(__file__).resolve().parents[1] / "bot", capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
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
    def __init__(self): self.messages=[]; self.markups=[]
    async def send_message(self, user, text, **kwargs): self.messages.append((user,text)); self.markups.append(kwargs.get("reply_markup"))
bot=FakeBot()
async def check():
    first=datetime(2026,12,7,4,0,tzinfo=timezone.utc)
    second=datetime(2026,12,7,8,10,tzinfo=timezone.utc)  # 13:00 - (60 + 30 запас + 20 сборы) = 11:10 MSK
    await main.send_study_notifications(bot,first)
    await main.send_study_notifications(bot,first)
    assert len(bot.messages)==1 and "Math" in bot.messages[0][1] and "11:40" in bot.messages[0][1]
    with main.Session() as db:
        changed=db.query(User).filter_by(telegram_id=123).one()
        changed.buffer_minutes=30; db.commit()
    with main.Session() as db:
        other=User(telegram_id=456, name="Other", home_address="Other 1", travel_mode="personal", first_notification_time="07:00", buffer_minutes=30)
        db.add(other); db.commit(); db.refresh(other)
        db.add(Lesson(user_id=other.id, subject="Physics", weekday=0, start_time="13:00", end_time="14:30", room="Б. Морская 67", campus="", week_parity="both"))
        db.add(EstimatedRoute(user_id=other.id, campus_key="morskaya", minutes=60, home_lat=59.9, home_lon=30.3, address="Other 1", travel_mode="personal", provider="Geoapify"))
        db.commit()
    await main.send_study_notifications(bot,datetime(2026,12,7,8,5,tzinfo=timezone.utc))  # за 5 минут до уведомления отдельных запросов геолокации нет
    assert len(bot.messages)==1
    await main.send_study_notifications(bot,second)
    assert len(bot.messages)==3
    for user,text in bot.messages[1:]:
        assert user in (123,456) and text.startswith("Пора собираться в университет!")
        assert "⏰ Рекомендуемое время выхода: 11:30." in text and "🚌 Примерное время в пути: 1 час." in text   # 13:00 - (60 + 30 запас)
        assert text.endswith("отправьте свою геолокацию")
    for markup in bot.markups:                                                                                 # у каждого сообщения есть кнопка отправки геолокации
        assert markup.keyboard[0][0].request_location is True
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
asyncio.run(main.send_study_notifications(bot,datetime(2026,12,7,8,10,tzinfo=timezone.utc)))
assert bot.messages==[]
"""
    restarted = subprocess.run([sys.executable, "-c", restart_script], env=env, cwd=Path(__file__).resolve().parents[1] / "bot", capture_output=True, text=True)
    assert restarted.returncode == 0, restarted.stderr

