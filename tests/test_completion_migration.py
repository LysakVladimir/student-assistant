import os
import subprocess
import sys


def test_additive_migration_preserves_old_user_and_lesson(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "old.db").as_posix()
    code = '''
from sqlalchemy import create_engine,inspect,text
from backend.app.config import settings
engine=create_engine(settings.database_url)
with engine.begin() as c:
    c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, telegram_id BIGINT, home_address VARCHAR(255), travel_mode VARCHAR(30))"))
    c.execute(text("CREATE TABLE lessons (id INTEGER PRIMARY KEY, user_id INTEGER, subject VARCHAR(180), weekday INTEGER, start_time VARCHAR(5), end_time VARCHAR(5))"))
    c.execute(text("CREATE TABLE estimated_routes (id INTEGER PRIMARY KEY, user_id INTEGER, campus_key VARCHAR(40), minutes INTEGER, home_lat FLOAT, home_lon FLOAT, address VARCHAR(255), travel_mode VARCHAR(30))"))
    c.execute(text("CREATE TABLE schedule_suggestions (id INTEGER PRIMARY KEY, user_id INTEGER, source_message_id INTEGER, lesson_id INTEGER, proposed_room VARCHAR(80), status VARCHAR(20))"))
    c.execute(text("INSERT INTO users (id,telegram_id,home_address,travel_mode) VALUES (1,900,'Saved address','personal')"))
    c.execute(text("INSERT INTO lessons (id,user_id,subject,weekday,start_time,end_time) VALUES (1,1,'Saved lesson',0,'09:00','10:00')"))
    c.execute(text("INSERT INTO schedule_suggestions (id,user_id,source_message_id,lesson_id,proposed_room,status) VALUES (1,1,1,1,'305','pending')"))
from backend.app.migrations import apply_migrations
apply_migrations()
apply_migrations()
with engine.connect() as c:
    assert c.execute(text("SELECT home_address FROM users WHERE id=1")).scalar()=="Saved address", 'address'
    assert c.execute(text("SELECT subject FROM lessons WHERE id=1")).scalar()=="Saved lesson", 'lesson'
    assert c.execute(text("SELECT weather_buffer_minutes FROM users WHERE id=1")).scalar()==10, 'weather buffer'
    assert c.execute(text("SELECT evening_reminder_time FROM users WHERE id=1")).scalar()=="20:00", 'evening'
    assert c.execute(text("SELECT manually_edited FROM lessons WHERE id=1")).scalar()==0, 'manual'
    assert 'route_attempts' in inspect(engine).get_table_names(), 'attempts'
    assert 'bag_taken' in inspect(engine).get_table_names(), 'bag'
    assert c.execute(text("SELECT proposed_room FROM schedule_suggestions WHERE id=1")).scalar()=='305', 'old suggestion'
    assert {'proposed_start_time','proposed_end_time'} <= {x['name'] for x in inspect(engine).get_columns('schedule_suggestions')}
'''
    result = subprocess.run([sys.executable,"-c",code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_duplicate_legacy_routes_are_preserved_without_destructive_deduplication(tmp_path):
    env=os.environ.copy()
    env['DATABASE_URL']='sqlite:///'+(tmp_path/'duplicate-routes.db').as_posix()
    code='''
from sqlalchemy import create_engine,inspect,text
from backend.app.config import settings
engine=create_engine(settings.database_url)
with engine.begin() as c:
    c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, telegram_id BIGINT, travel_mode VARCHAR(30))"))
    c.execute(text("CREATE TABLE lessons (id INTEGER PRIMARY KEY, user_id INTEGER)"))
    c.execute(text("CREATE TABLE estimated_routes (id INTEGER PRIMARY KEY, user_id INTEGER, campus_key VARCHAR(40), minutes INTEGER)"))
    c.execute(text("INSERT INTO users VALUES (1,123,'personal')"))
    c.execute(text("INSERT INTO estimated_routes VALUES (1,1,'morskaya',30),(2,1,'morskaya',35)"))
from backend.app.migrations import apply_migrations
apply_migrations()
with engine.connect() as c:
    assert c.execute(text("SELECT COUNT(*) FROM estimated_routes")).scalar()==2
    assert not any(i['name']=='uq_estimated_route_user_campus' for i in inspect(engine).get_indexes('estimated_routes'))
'''
    result=subprocess.run([sys.executable,'-c',code],env=env,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_migration_splits_room_and_campus_from_old_guap_rows(tmp_path):
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///" + (tmp_path / "old-locations.db").as_posix()
    code = '''
from sqlalchemy import create_engine, text
from backend.app.config import settings
engine = create_engine(settings.database_url)
with engine.begin() as c:
    c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, telegram_id BIGINT, travel_mode VARCHAR(30))"))
    c.execute(text("CREATE TABLE lessons (id INTEGER PRIMARY KEY, user_id INTEGER, subject VARCHAR(180), weekday INTEGER, start_time VARCHAR(5), end_time VARCHAR(5), room VARCHAR(80), campus VARCHAR(180), notes TEXT)"))
    c.execute(text("CREATE TABLE estimated_routes (id INTEGER PRIMARY KEY, user_id INTEGER, campus_key VARCHAR(40), minutes INTEGER)"))
    c.execute(text("INSERT INTO users VALUES (1, 123, 'personal')"))
    c.execute(text("INSERT INTO lessons (id,user_id,subject,weekday,start_time,end_time,room,campus,notes) VALUES (1,1,'Physics',0,'09:00','10:00','52-35 (Б. Морская 67)','Кафедра 41','')"))
    c.execute(text("INSERT INTO lessons (id,user_id,subject,weekday,start_time,end_time,room,campus,notes) VALUES (2,1,'Math',1,'09:00','10:00','11-11','Б. Морская, 67','')"))
from backend.app.migrations import apply_migrations
apply_migrations()
apply_migrations()
with engine.connect() as c:
    row = c.execute(text("SELECT room, campus, notes FROM lessons WHERE id=1")).first()
    assert row.room == '52-35', row
    assert row.campus == 'Б. Морская, 67', row
    assert 'кафедра' in (row.notes or '').lower(), row
    row2 = c.execute(text("SELECT room, campus FROM lessons WHERE id=2")).first()
    assert (row2.room, row2.campus) == ('11-11', 'Б. Морская, 67'), row2
'''
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
