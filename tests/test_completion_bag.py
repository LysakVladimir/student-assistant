import os
import subprocess
import sys

def test_bag_rule_edit_isolated(tmp_path):
    env = os.environ.copy()
    env['DATABASE_URL'] = 'sqlite:///' + (tmp_path / 'rules.db').as_posix()
    code = '''
from backend.app.main import update_bag_rule
from backend.app.db import SessionLocal
from backend.app.models import User, BagRule
from backend.app.schemas import BagRuleIn
from fastapi import HTTPException
with SessionLocal() as db:
    a=User(telegram_id=101); b=User(telegram_id=102)
    db.add_all([a,b]); db.commit()
    r=BagRule(user_id=a.id,match_type="always",items="pen")
    db.add(r); db.commit()
    payload=BagRuleIn(match_type="keyword",match_value="physics",items="coat",enabled=False)
    try:
        update_bag_rule(r.id,payload,db,b)
        raise AssertionError("cross-user write allowed")
    except HTTPException as e:
        assert e.status_code==404
    update_bag_rule(r.id,payload,db,a)
    db.refresh(r)
    assert r.items=="coat" and not r.enabled and r.match_value=="physics"
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
