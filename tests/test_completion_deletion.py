import os
import subprocess
import sys


def test_confirmed_account_deletion_preserves_other_users(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "delete.db").as_posix()
    code = '''
from datetime import datetime
from fastapi import HTTPException
from backend.app.main import delete_my_data
from backend.app.db import SessionLocal
from backend.app.models import User, Lesson, EstimatedRoute, ChatMessage, TelegramChat, ChatAccess, AgentConversation, MemoryFact, UserTaskState
with SessionLocal() as db:
    a=User(telegram_id=401,home_address="Private street")
    b=User(telegram_id=402,home_address="Other street")
    db.add_all([a,b]);db.flush()
    db.add_all([Lesson(user_id=a.id,subject="A",weekday=0,start_time="09:00",end_time="10:00"),
                Lesson(user_id=b.id,subject="B",weekday=0,start_time="09:00",end_time="10:00"),
                EstimatedRoute(user_id=a.id,campus_key="a",minutes=10,home_lat=59.0,home_lon=30.0,address="Private street",travel_mode="personal"),
                AgentConversation(user_id=a.id,role="user",content="private")])
    chat=TelegramChat(telegram_chat_id=-100);db.add(chat);db.flush()
    db.add_all([ChatAccess(user_id=a.id,chat_id=chat.id),ChatAccess(user_id=b.id,chat_id=chat.id),
                ChatMessage(chat_id=chat.id,telegram_message_id=1,author_telegram_id=a.telegram_id,sent_at=datetime.utcnow(),content="private"),
                ChatMessage(chat_id=chat.id,telegram_message_id=2,author_telegram_id=b.telegram_id,sent_at=datetime.utcnow(),content="keep")])
    db.flush()
    message=db.query(ChatMessage).filter_by(author_telegram_id=a.telegram_id).first()
    fact=MemoryFact(chat_id=chat.id,source_message_id=message.id,kind="task",statement="private task")
    db.add(fact);db.flush()
    db.add(UserTaskState(user_id=a.id,fact_id=fact.id,done=True))
    db.commit();aid=a.id;bid=b.id
    try:
        delete_my_data("no",db,a)
        raise AssertionError("missing confirmation accepted")
    except HTTPException as error: assert error.status_code==400
    assert db.query(User).filter_by(id=aid).count()==1
    assert delete_my_data("DELETE MY DATA",db,a)=={"ok":True}
    assert db.query(User).filter_by(id=aid).count()==0
    assert db.query(User).filter_by(id=bid).count()==1
    assert db.query(EstimatedRoute).filter_by(user_id=aid).count()==0
    assert db.query(AgentConversation).filter_by(user_id=aid).count()==0
    assert db.query(UserTaskState).filter_by(user_id=aid).count()==0
    assert db.query(ChatMessage).filter_by(author_telegram_id=401).count()==0
    assert db.query(ChatMessage).filter_by(author_telegram_id=402).count()==1
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
