import asyncio
import json
import os
import subprocess
import sys


def test_agent_tool_call_validates_and_persists_only_for_current_user(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "agent-tools.db").as_posix()
    code = '''
import asyncio,json
from backend.app import agent
from backend.app.agent_tools import execute_tool
from backend.app.db import SessionLocal
from backend.app.models import User,BagRule
from backend.app.migrations import apply_migrations
apply_migrations()
with SessionLocal() as db:
    a=User(telegram_id=801);b=User(telegram_id=802);db.add_all([a,b]);db.commit()
    responses=[({"role":"assistant","content":None,"tool_calls":[{"id":"1","type":"function","function":{"name":"add_bag_rule","arguments":json.dumps({"match_type":"keyword","match_value":"физика","items":"халат"})}}]},{"model":"mock"}),
               ({"role":"assistant","content":"Правило добавлено"},{"model":"mock"})]
    async def fake_chat(db,**kwargs): return responses.pop(0)
    agent.ai_runtime.chat=fake_chat
    result=asyncio.run(agent.agent_reply(db,a,"Добавь правило: на физику брать халат"))
    assert result["tools"]==["add_bag_rule"] and "добавлено" in result["answer"]
    assert db.query(BagRule).filter_by(user_id=a.id).count()==1
    assert db.query(BagRule).filter_by(user_id=b.id).count()==0
    denied=asyncio.run(execute_tool(db,b,"add_bag_rule",{"items":"secret"},user_message="Что взять?"))
    assert denied["error"]=="explicit_user_request_required"
    bad=asyncio.run(execute_tool(db,a,"set_setting",{"name":"buffer_minutes","value":999},user_message="Установи запас"))
    assert bad["error"]=="invalid_arguments"
'''
    result = subprocess.run([sys.executable,"-c",code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_schedule_tool_requires_owner_and_explicit_room(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'schedule-tools.db').as_posix()
    code='''
import asyncio
from backend.app.agent_tools import execute_tool
from backend.app.migrations import apply_migrations
from backend.app.db import SessionLocal
from backend.app.models import User,Lesson
apply_migrations()
with SessionLocal() as db:
    a=User(telegram_id=850);b=User(telegram_id=851)
    db.add_all([a,b]);db.flush()
    lesson=Lesson(user_id=a.id,subject="Math",weekday=0,start_time="09:00",end_time="10:00",room="101")
    db.add(lesson);db.commit()
    args={"lesson_id":lesson.id,"room":"305"}
    forbidden=asyncio.run(execute_tool(db,b,"update_lesson",args,user_message="Поменяй аудиторию на 305"))
    assert forbidden["error"]=="lesson_not_found"
    not_requested=asyncio.run(execute_tool(db,a,"update_lesson",args,user_message="Где моя пара?"))
    assert not_requested["error"]=="explicit_user_request_or_valid_room_required"
    applied=asyncio.run(execute_tool(db,a,"update_lesson",args,user_message="Поменяй аудиторию на 305"))
    db.refresh(lesson)
    assert applied["ok"] and lesson.room=="305" and lesson.manually_edited
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
