import os
import subprocess
import sys


def test_lesson_edit_survives_import(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'lessons.db').as_posix()
    code='''
from unittest.mock import patch
from backend.app.main import update_lesson
from backend.app.schemas import LessonIn
from backend.app.db import SessionLocal
from backend.app.models import User, Lesson
from backend.app.services import save_guap_schedule
from fastapi import HTTPException
with SessionLocal() as db:
    a=User(telegram_id=31);b=User(telegram_id=32);db.add_all([a,b]);db.commit()
    x=Lesson(user_id=a.id,subject="Old",weekday=0,start_time="09:00",end_time="10:30",room="100",campus="A",manually_edited=False)
    db.add(x);db.commit()
    payload=LessonIn(subject="Corrected",weekday=0,start_time="09:00",end_time="10:30",room="101",campus="A")
    try:
        update_lesson(x.id,payload,db,b)
        raise AssertionError("foreign lesson was modified")
    except HTTPException as e: assert e.status_code==404
    update_lesson(x.id,payload,db,a)
    data={"Понедельник":[{"time":"09:00–10:30","subject":"Imported","type":"лекция","location":"200","department":"A"}]}
    with patch("backend.app.services.get_guap_schedule_by_name",return_value=data):
        save_guap_schedule(db,a,"4414",replace=True)
    db.refresh(x)
    assert x.subject=="Corrected" and x.room=="101" and x.manually_edited
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
