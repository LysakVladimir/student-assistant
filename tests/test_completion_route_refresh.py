import os
import subprocess
import sys


def test_day_of_trip_route_refresh_updates_estimate_once(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'refresh.db').as_posix()
    env['TELEGRAM_BOT_TOKEN']='123456:TEST'
    env['GEOAPIFY_API_KEY']='test-key-only'
    code='''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,EstimatedRoute,AgentNotification
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    user=User(telegram_id=1601,home_address="Test 1",travel_mode="personal",first_notification_time="07:00",buffer_minutes=20)
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Math",weekday=0,start_time="13:00",end_time="14:00",room="Б. Морская 67"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=60,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="personal",provider="Geoapify",calculated_at=datetime(2026,12,6)))
    db.commit()
calls=[]
def fake_route(*args): calls.append(args);return 50
main.route_minutes=fake_route
class Bot:
    def __init__(self): self.messages=[]
    async def send_message(self,uid,text,**kwargs): self.messages.append(text)
bot=Bot()
async def run():
    now=datetime(2026,12,7,4,0,tzinfo=timezone.utc)
    await main.send_study_notifications(bot,now)
    await main.send_study_notifications(bot,now)
    assert len(calls)==1 and len(bot.messages)==1
    assert "11:50" in bot.messages[0]
    with main.Session() as db:
        assert db.query(EstimatedRoute).filter_by(user_id=1,campus_key="morskaya").one().minutes==50
        assert db.query(AgentNotification).filter_by(kind="study_route_refresh").count()==1
asyncio.run(run())
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,cwd=os.path.join(os.getcwd(),'bot'),capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_failed_day_of_trip_refresh_preserves_old_estimate(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'failed-refresh.db').as_posix()
    env['TELEGRAM_BOT_TOKEN']='123456:TEST'
    env['GEOAPIFY_API_KEY']='test-key-only'
    code='''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,EstimatedRoute
from route_service import RouteUnavailable
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    user=User(telegram_id=1602,home_address="Test 1",travel_mode="personal",first_notification_time="07:00",buffer_minutes=20)
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Math",weekday=0,start_time="13:00",end_time="14:00",room="Б. Морская 67"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=60,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="personal",provider="Geoapify",calculated_at=datetime(2026,12,6)))
    db.commit()
def unavailable(*args): raise RouteUnavailable("Geoapify service is unavailable")
main.route_minutes=unavailable
class Bot:
    def __init__(self): self.messages=[]
    async def send_message(self,uid,text,**kwargs): self.messages.append(text)
bot=Bot()
asyncio.run(main.send_study_notifications(bot,datetime(2026,12,7,4,0,tzinfo=timezone.utc)))
with main.Session() as db: assert db.query(EstimatedRoute).filter_by(user_id=1,campus_key="morskaya").one().minutes==60
assert len(bot.messages)==1 and "11:40" in bot.messages[0]
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,cwd=os.path.join(os.getcwd(),'bot'),capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_weather_check_uses_refreshed_departure_time(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'refresh-weather.db').as_posix()
    env['TELEGRAM_BOT_TOKEN']='123456:TEST'
    env['GEOAPIFY_API_KEY']='test-key-only'
    code='''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,EstimatedRoute,AgentNotification
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    user=User(telegram_id=1603,home_address="Test 1",travel_mode="walking",first_notification_time="05:50",buffer_minutes=20)
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Math",weekday=0,start_time="09:00",end_time="10:00",room="Б. Морская 67"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=60,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="walking",provider="Geoapify",calculated_at=datetime(2026,12,6)))
    db.commit()
main.route_minutes=lambda *args:50
weather_calls=[]
async def weather(*args,**kwargs):
    weather_calls.append(1)
    return {"available":True,"forecast_hours":[{"at":"2026-12-07T07:50","precip_prob":80,"icon":"🌧️"}]}
main.backend_post=weather
class Bot:
    async def send_message(self,*args,**kwargs): pass
asyncio.run(main.send_study_notifications(Bot(),datetime(2026,12,7,2,50,tzinfo=timezone.utc)))
assert len(weather_calls)>=1
with main.Session() as db:
    assert db.query(AgentNotification).filter_by(kind="study_weather_baseline").count()==1
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,cwd=os.path.join(os.getcwd(),'bot'),capture_output=True,text=True)
    assert result.returncode==0,result.stderr
