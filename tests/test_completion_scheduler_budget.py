import os
import subprocess
import sys


def test_weather_api_calls_are_bounded_per_scheduler_tick(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'budget.db').as_posix()
    env['TELEGRAM_BOT_TOKEN']='123456:TEST'
    env['WEATHER_CHECKS_PER_TICK']='5'
    code='''
import asyncio
from datetime import datetime,timezone
from app_models import Base,User,Lesson,EstimatedRoute,AgentNotification
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    for index in range(25):
        user=User(telegram_id=1000+index,home_address="Test 1",travel_mode="public_transport",buffer_minutes=20)
        db.add(user);db.flush()
        db.add(Lesson(user_id=user.id,subject="Math",weekday=0,start_time="13:00",end_time="14:00",room="Б. Морская 67"))
        db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=60,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="public_transport",provider="Geoapify"))
    db.commit()
calls=[]
async def weather(path,payload,**kwargs):
    calls.append(payload["telegram_id"])
    return {"available":False}
main.backend_post=weather
class Bot:
    async def send_message(self,*args,**kwargs): pass
asyncio.run(main.send_study_notifications(Bot(),datetime(2026,12,7,6,40,tzinfo=timezone.utc)))
assert len(calls)==5
with main.Session() as db: assert db.query(AgentNotification).filter_by(kind="study_weather_baseline").count()==5
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,cwd=os.path.join(os.getcwd(),'bot'),capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_notification_user_scan_uses_bounded_pages(tmp_path):
    env = os.environ.copy()
    env['DATABASE_URL'] = 'sqlite:///' + (tmp_path / 'pages.db').as_posix()
    env['TELEGRAM_BOT_TOKEN'] = '123456:TEST'
    env['NOTIFICATION_USER_BATCH_SIZE'] = '5'
    code = '''
import asyncio
from app_models import Base, User
import main
Base.metadata.create_all(main.engine)
with main.Session() as db:
    db.add_all([User(telegram_id=2000+i) for i in range(13)])
    db.commit()
async def scan():
    return [user_id async for user_id in main._notification_user_ids()]
ids = asyncio.run(scan())
assert len(ids)==13 and ids==sorted(set(ids))
'''
    result = subprocess.run([sys.executable, '-c', code], env=env,
                            cwd=os.path.join(os.getcwd(), 'bot'), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
