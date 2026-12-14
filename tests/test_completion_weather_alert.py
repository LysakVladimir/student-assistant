import os
import subprocess
import sys


def test_weather_change_revises_departure_once(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "weather-alert.db").as_posix()
    env["TELEGRAM_BOT_TOKEN"] = "123456:TEST"
    script = '''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,EstimatedRoute,AgentNotification
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    user=User(telegram_id=950,home_address="Test 1",travel_mode="public_transport",buffer_minutes=20,prep_minutes=30,weather_buffer_minutes=10)
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Math",weekday=0,start_time="13:00",end_time="14:00",room="Б. Морская 67"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=60,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="public_transport",provider="Geoapify"))
    db.commit()
calls=[]
async def weather(path,payload,**kwargs):
    calls.append(path)
    rain=len(calls)>1
    return {"available":True,"forecast_hours":[{"at":"2026-12-07T11:00","precip_prob":80 if rain else 10}]}
main.backend_post=weather
class Bot:
    def __init__(self): self.messages=[]
    async def send_message(self,uid,text,**kwargs): self.messages.append(text)
bot=Bot()
async def run():
    await main.send_study_notifications(bot,datetime(2026,12,7,6,40,tzinfo=timezone.utc))
    assert len(calls)==1 and bot.messages==[]
    await main.send_study_notifications(bot,datetime(2026,12,7,7,40,tzinfo=timezone.utc))
    assert len(calls)==2 and len(bot.messages)==1 and "11:30" in bot.messages[0]
    await main.send_study_notifications(bot,datetime(2026,12,7,7,40,tzinfo=timezone.utc))
    assert len(calls)==2 and len(bot.messages)==1
    await main.send_study_notifications(bot,datetime(2026,12,7,8,0,tzinfo=timezone.utc))
    assert len(bot.messages)==2 and "11:30" in bot.messages[1] and "запас 10" in bot.messages[1]
    with main.Session() as db: assert db.query(AgentNotification).filter_by(kind="study_weather_alert").count()==1
asyncio.run(run())
'''
    result = subprocess.run([sys.executable,"-c",script],env=env,cwd=os.path.join(os.getcwd(),"bot"),capture_output=True,text=True)
    assert result.returncode==0,result.stderr
