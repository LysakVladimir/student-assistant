import os
import subprocess
import sys


def test_bag_taken_is_scoped_by_user_and_day(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "taken.db").as_posix()
    code = '''
from backend.app.main import get_bag_taken,set_bag_taken
from backend.app.db import SessionLocal
from backend.app.models import User
with SessionLocal() as db:
    a=User(telegram_id=71);b=User(telegram_id=72);db.add_all([a,b]);db.commit()
    assert set_bag_taken({"day":"2026-12-10","item":"зонт","taken":True},db,a)=={"ok":True}
    assert get_bag_taken("2026-12-10",db,a)==["зонт"]
    assert get_bag_taken("2026-12-11",db,a)==[]
    assert get_bag_taken("2026-12-10",db,b)==[]
    set_bag_taken({"day":"2026-12-10","item":"зонт","taken":False},db,a)
    assert get_bag_taken("2026-12-10",db,a)==[]
'''
    result = subprocess.run([sys.executable,"-c",code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
