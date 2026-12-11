import os
import subprocess
import sys


def test_group_room_change_requires_user_confirmation(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'suggest.db').as_posix()
    code='''
import asyncio
from fastapi import HTTPException
from backend.app.main import apply_schedule_suggestion,get_schedule_suggestions
from backend.app.memory import ingest_message
from backend.app.db import SessionLocal
from backend.app.models import User,Lesson,TelegramChat,ChatAccess,ScheduleSuggestion
with SessionLocal() as db:
    a=User(telegram_id=910);b=User(telegram_id=911);chat=TelegramChat(telegram_chat_id=-100123,analysis_enabled=True)
    db.add_all([a,b,chat]);db.flush()
    lesson=Lesson(user_id=a.id,subject="Math",weekday=1,start_time="09:00",end_time="10:00",room="101")
    db.add_all([lesson,ChatAccess(user_id=a.id,chat_id=chat.id,enabled=True)])
    db.commit()
    payload={"chat_id":-100123,"message_id":22,"author_id":700,"sent_at":"2026-12-07T10:00:00+00:00","content":"Завтра пару перенесли в 305 аудиторию"}
    result=asyncio.run(ingest_message(db,payload))
    assert any(n.get("kind")=="schedule_suggestion" for n in result["notifications"])
    suggestions=get_schedule_suggestions(db,a)
    assert len(suggestions)==1 and suggestions[0]["proposed_room"]=="305"
    db.refresh(lesson);assert lesson.room=="101"
    try:
        apply_schedule_suggestion(suggestions[0]["id"],db,b)
        raise AssertionError("foreign suggestion applied")
    except HTTPException as error: assert error.status_code==404
    apply_schedule_suggestion(suggestions[0]["id"],db,a)
    db.refresh(lesson)
    assert lesson.room=="305" and lesson.manually_edited
    assert get_schedule_suggestions(db,a)==[]
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_group_time_change_requires_user_confirmation(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'suggest-time.db').as_posix()
    code='''
import asyncio
from backend.app.main import apply_schedule_suggestion,get_schedule_suggestions
from backend.app.memory import ingest_message
from backend.app.db import SessionLocal
from backend.app.models import User,Lesson,TelegramChat,ChatAccess
with SessionLocal() as db:
    user=User(telegram_id=912);chat=TelegramChat(telegram_chat_id=-100124,analysis_enabled=True)
    db.add_all([user,chat]);db.flush()
    lesson=Lesson(user_id=user.id,subject="Math",weekday=1,start_time="09:00",end_time="10:30",room="101")
    db.add_all([lesson,ChatAccess(user_id=user.id,chat_id=chat.id,enabled=True)]);db.commit()
    result=asyncio.run(ingest_message(db,{"chat_id":-100124,"message_id":23,"author_id":700,
        "sent_at":"2026-12-07T10:00:00+00:00","content":"Завтра пару перенесли на 11:00"}))
    assert any(n.get("kind")=="schedule_suggestion" for n in result["notifications"])
    suggestion=get_schedule_suggestions(db,user)[0]
    assert suggestion["proposed_start_time"]=="11:00" and suggestion["proposed_end_time"]=="12:30"
    db.refresh(lesson);assert (lesson.start_time,lesson.end_time)==("09:00","10:30")
    apply_schedule_suggestion(suggestion["id"],db,user)
    db.refresh(lesson)
    assert (lesson.start_time,lesson.end_time)==("11:00","12:30") and lesson.manually_edited
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_ambiguous_group_time_message_requires_choosing_lesson(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'suggest-ambiguous.db').as_posix()
    code='''
import asyncio
from backend.app.main import get_schedule_suggestions,apply_schedule_suggestion
from backend.app.memory import ingest_message
from backend.app.db import SessionLocal
from backend.app.models import User,Lesson,TelegramChat,ChatAccess
with SessionLocal() as db:
    user=User(telegram_id=913);chat=TelegramChat(telegram_chat_id=-100125,analysis_enabled=True)
    db.add_all([user,chat]);db.flush()
    db.add(ChatAccess(user_id=user.id,chat_id=chat.id,enabled=True))
    db.add_all([Lesson(user_id=user.id,subject=subject,weekday=1,start_time=start,end_time=end,room='101')
                for subject,start,end in [('Math','09:00','10:30'),('Physics','11:00','12:30')]])
    db.commit()
    result=asyncio.run(ingest_message(db,{"chat_id":-100125,"message_id":24,"author_id":700,
        "sent_at":"2026-12-07T10:00:00+00:00","content":"Завтра пару перенесли на 13:00"}))
    suggestions=get_schedule_suggestions(db,user)
    assert len(suggestions)==2
    assert sum(n.get('kind')=='schedule_suggestion' for n in result['notifications'])==1
    lessons=db.query(Lesson).order_by(Lesson.start_time).all()
    assert [l.start_time for l in lessons]==['09:00','11:00']
    chosen=next(s for s in suggestions if s['lesson_id']==lessons[0].id)
    apply_schedule_suggestion(chosen['id'],db,user)
    db.refresh(lessons[0]);db.refresh(lessons[1])
    assert lessons[0].start_time=='13:00' and lessons[1].start_time=='11:00'
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
