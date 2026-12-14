import os
import subprocess
import sys


def test_task_completion_is_private_and_requires_chat_access(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'tasks.db').as_posix()
    code='''
from datetime import datetime
from fastapi import HTTPException
from backend.app.main import set_my_task_status,agent_facts
from backend.app.db import SessionLocal
from backend.app.models import User,TelegramChat,ChatAccess,ChatMessage,MemoryFact,UserTaskState
with SessionLocal() as db:
    a=User(telegram_id=2001);b=User(telegram_id=2002);chat=TelegramChat(telegram_chat_id=-300)
    db.add_all([a,b,chat]);db.flush()
    db.add(ChatAccess(user_id=a.id,chat_id=chat.id,enabled=True))
    msg=ChatMessage(chat_id=chat.id,telegram_message_id=1,sent_at=datetime.utcnow(),content="task")
    db.add(msg);db.flush()
    fact=MemoryFact(chat_id=chat.id,source_message_id=msg.id,kind="task",statement="Submit lab")
    db.add(fact);db.commit()
    try:
        set_my_task_status(fact.id,{"done":True},db,b)
        raise AssertionError("cross-user task update accepted")
    except HTTPException as error: assert error.status_code==404
    assert set_my_task_status(fact.id,{"done":True},db,a)["done"]
    assert agent_facts("task",db,a)[0]["done_for_me"]
    assert agent_facts("task",db,b)==[]
    assert db.query(UserTaskState).filter_by(user_id=b.id).count()==0
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_retention_removes_task_states_before_old_facts(tmp_path):
    env = os.environ.copy()
    env['DATABASE_URL'] = 'sqlite:///' + (tmp_path / 'retention.db').as_posix()
    code = '''
from datetime import datetime, timedelta
from backend.app.db import SessionLocal
from backend.app.migrations import apply_migrations
from backend.app.memory import purge_expired
from backend.app.models import User, TelegramChat, ChatMessage, MemoryFact, UserTaskState

apply_migrations()
with SessionLocal() as db:
    user=User(telegram_id=12345)
    chat=TelegramChat(telegram_chat_id=-12345)
    db.add_all([user,chat]);db.flush()
    message=ChatMessage(chat_id=chat.id,telegram_message_id=1,sent_at=datetime.utcnow()-timedelta(days=10),content='old task')
    db.add(message);db.flush()
    fact=MemoryFact(chat_id=chat.id,source_message_id=message.id,kind='task',statement='old task')
    db.add(fact);db.flush()
    db.add(UserTaskState(user_id=user.id,fact_id=fact.id,done=True));db.commit()
    assert purge_expired(db, 7)==1
    assert db.query(UserTaskState).count()==0
    assert db.query(MemoryFact).count()==0
    assert db.query(ChatMessage).count()==0
'''
    result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
