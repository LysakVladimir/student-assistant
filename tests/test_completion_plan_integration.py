import os
import subprocess
import sys


def test_plan_api_applies_rain_to_departure_and_bag(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'plan.db').as_posix()
    code='''
import asyncio
from datetime import date,datetime,timedelta
from unittest.mock import patch
from backend.app import main
from backend.app.db import SessionLocal
from backend.app.models import User,Lesson,EstimatedRoute
today=date.today()
with SessionLocal() as db:
    user=User(telegram_id=333,home_address="Test 1",travel_mode="walking",buffer_minutes=10,weather_buffer_minutes=12)
    db.add(user);db.flush()
    db.add(Lesson(user_id=user.id,subject="Math",weekday=today.weekday(),start_time="13:00",end_time="14:00",room="Б. Морская 67"))
    db.add(EstimatedRoute(user_id=user.id,campus_key="morskaya",minutes=60,home_lat=59.9,home_lon=30.3,address="Test 1",travel_mode="walking",provider="Geoapify"))
    db.commit()
    at=today.isoformat()+"T11:00"
    async def weather(user,db): return {"available":True,"hours":[{"at":at,"precip_prob":85,"icon":"🌧️","label":"дождь"}]}
    with patch.object(main,"get_weather_forecast",weather):
        result=asyncio.run(main.plan("today",db,user))
    assert result["departure_time"]=="11:38"
    assert result["weather_adjustment_minutes"]==12
    assert result["auto_bag"]==["зонт"]
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
