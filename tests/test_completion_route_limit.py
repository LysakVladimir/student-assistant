import os
import subprocess
import sys


def test_user_route_request_limit_keeps_settings_and_cached_routes(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "route-limit.db").as_posix()
    env["GEOAPIFY_USER_HOURLY_LIMIT"] = "1"
    code = '''
from unittest.mock import patch
from backend.app.main import patch_me
from backend.app.db import SessionLocal
from backend.app.models import User,EstimatedRoute,RouteAttempt
from backend.app.schemas import UserPatch
with SessionLocal() as db:
    user=User(telegram_id=300);db.add(user);db.commit()
    estimates=((59.9,30.3),{"morskaya":30,"lensoveta":40,"gastello":50})
    with patch("backend.app.main.estimate_all",return_value=estimates) as mock:
        assert patch_me(UserPatch(home_address="Санкт-Петербург, ул. Первая, 1"),db,user)["routes_updated"]
        result=patch_me(UserPatch(home_address="Санкт-Петербург, ул. Вторая, 2",first_notification_time="08:00"),db,user)
        assert not result["routes_updated"] and "лимит" in result["routes_error"]
        assert mock.call_count==1
    db.refresh(user)
    assert user.home_address.endswith("Вторая, 2") and user.first_notification_time=="08:00"
    assert db.query(EstimatedRoute).filter_by(user_id=user.id).count()==3
    assert db.query(RouteAttempt).filter_by(user_id=user.id).count()==1
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_partial_route_cache_recalculates_missing_campuses(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'partial-routes.db').as_posix()
    code='''
from unittest.mock import patch
from backend.app.main import patch_me
from backend.app.db import SessionLocal
from backend.app.models import User,EstimatedRoute
from backend.app.schemas import UserPatch
with SessionLocal() as db:
    user=User(telegram_id=301,home_address='Санкт-Петербург, улица Первая, 1',travel_mode='personal')
    db.add(user);db.flush()
    db.add(EstimatedRoute(user_id=user.id,campus_key='morskaya',minutes=30,home_lat=59.9,home_lon=30.3,
                          address=user.home_address,travel_mode='personal',provider='Geoapify'))
    db.commit()
    estimates=((59.9,30.3),{'morskaya':31,'lensoveta':41,'gastello':51})
    with patch('backend.app.main.estimate_all',return_value=estimates) as mock:
        result=patch_me(UserPatch(home_address=user.home_address),db,user)
        assert result['routes_updated'] and mock.call_count==1
    assert db.query(EstimatedRoute).filter_by(user_id=user.id).count()==3
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr
