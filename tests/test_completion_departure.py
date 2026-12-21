import os
import subprocess
import sys


def test_departure_alarm_and_snooze_state(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "departure.db").as_posix()
    env["TELEGRAM_BOT_TOKEN"] = "123456:TEST"
    script = '''
import asyncio,json
from datetime import date,datetime,timedelta,timezone
from types import SimpleNamespace
from app_models import Base,User,Lesson,EstimatedRoute,AgentNotification
import main
Base.metadata.create_all(main.engine)
day=date(2026,12,7)
with main.Session() as db:
    user=User(telegram_id=901,home_address="Test 1",travel_mode="personal",prep_minutes=30,buffer_minutes=20)
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Math",weekday=0,start_time="13:00",end_time="14:00",room="Б. Морская 67"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=60,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="personal",provider="Geoapify"))
    db.commit()
class Bot:
    def __init__(self): self.messages=[]
    async def send_message(self,uid,text,**kwargs): self.messages.append((uid,text,kwargs))
bot=Bot()
async def check():
    await main.send_study_notifications(bot,datetime(2026,12,7,8,35,tzinfo=timezone.utc))
    assert len(bot.messages)==1 and "Выходить через 5 минут" in bot.messages[0][1]
    await main.send_study_notifications(bot,datetime(2026,12,7,8,35,tzinfo=timezone.utc))
    assert len(bot.messages)==1
    with main.Session() as db:
        note=db.query(AgentNotification).filter_by(kind="study_departure").one()
        assert json.loads(note.content)["state"]=="pending"
    with main.Session() as db:
        user=db.query(User).filter_by(telegram_id=901).one()
        future=(datetime.now(main.user_zone(user.timezone))+timedelta(minutes=10)).isoformat()
        note=db.query(AgentNotification).filter_by(kind="study_departure").one()
        today = datetime.now(main.user_zone("Europe/Moscow")).date()
        note.dedupe_key=f"study:departure:{user.id}:{today.isoformat()}"
        note.content=json.dumps({"state":"pending","leave":future})
        db.commit()
    class Call:
        data=f"departure:snooze:{datetime.now(main.user_zone('Europe/Moscow')).date().isoformat()}"
        from_user=SimpleNamespace(id=901)
        def __init__(self): self.answers=[]
        async def answer(self,text,**kwargs): self.answers.append(text)
    call=Call();await main.departure_action(call)
    assert "через 5 минут" in call.answers[0]
    with main.Session() as db:
        note=db.query(AgentNotification).filter_by(kind="study_departure").one()
        assert json.loads(note.content)["state"]=="snoozed"
        state=json.loads(note.content)
        state["snooze_until"]=(datetime.now(main.user_zone("Europe/Moscow"))-timedelta(seconds=1)).isoformat()
        note.content=json.dumps(state)
        db.commit()
    before=len(bot.messages)
    await main.send_study_notifications(bot,datetime.now(timezone.utc))
    await main.send_study_notifications(bot,datetime.now(timezone.utc))
    assert len(bot.messages)==before+1 and "Напоминание, отложенное на 5 мин." in bot.messages[-1][1]
asyncio.run(check())
'''
    result = subprocess.run([sys.executable,"-c",script],env=env,cwd=os.path.join(os.getcwd(),"bot"),capture_output=True,text=True)
    assert result.returncode==0,result.stderr
