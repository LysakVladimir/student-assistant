import os
import subprocess
import sys


def test_production_rejects_dev_auth(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'prod.db').as_posix()
    env['APP_ENVIRONMENT']='production'
    env['DEV_AUTH']='true'
    result=subprocess.run([sys.executable,'-c','from backend.app.config import settings'],env=env,capture_output=True,text=True)
    assert result.returncode!=0 and 'DEV_AUTH must be disabled' in result.stderr
    env['DEV_AUTH']='false'
    env['ODD_WEEK_REFERENCE']='2026-09-01'
    env['INTERNAL_API_TOKEN']='a'*40
    env['APP_SECRET']='b'*40
    env['TELEGRAM_BOT_TOKEN']='123456:TEST'
    result=subprocess.run([sys.executable,'-c','from backend.app.config import settings; assert not settings.dev_auth'],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_production_requires_verified_week_reference(tmp_path):
    env = os.environ.copy()
    env.update(DATABASE_URL='sqlite:///'+(tmp_path/'parity.db').as_posix(), APP_ENVIRONMENT='production', DEV_AUTH='false',
               INTERNAL_API_TOKEN='a'*40, APP_SECRET='b'*40, TELEGRAM_BOT_TOKEN='123456:TEST')
    env['ODD_WEEK_REFERENCE'] = ''
    missing = subprocess.run([sys.executable,'-c','from backend.app.config import settings'],env=env,capture_output=True,text=True)
    assert missing.returncode != 0 and 'ODD_WEEK_REFERENCE' in missing.stderr
    env['ODD_WEEK_REFERENCE'] = '2026-02-30'
    invalid = subprocess.run([sys.executable,'-c','from backend.app.config import settings'],env=env,capture_output=True,text=True)
    assert invalid.returncode != 0 and 'ODD_WEEK_REFERENCE' in invalid.stderr
