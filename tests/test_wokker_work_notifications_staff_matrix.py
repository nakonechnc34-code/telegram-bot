"""Disposable PostgreSQL recipient matrix; never sends or stages work."""
from datetime import date,timedelta
import os

import pytest

def test_consent_exact_device_and_four_current_sources(monkeypatch):
    dsn=os.getenv("WOKKER_WORK_CI_DSN")
    if dsn!="postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci":
        pytest.skip("requires dedicated disposable PostgreSQL")
    import psycopg2
    from psycopg2.extras import RealDictCursor
    from routes import medbooks, wokker_work_notifications as work
    from utils.wokker_notification_contract import Event,Kind,restaurant_ref
    for name in ("SCHEDULE","ORDERS","NEWS","MEDBOOKS"):
        monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_"+name,"1")
    monkeypatch.delenv("WOKKER_WORK_PUSH_LOGINS",raising=False)
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START","2026-01-01")
    monkeypatch.setattr(work,"home_access",lambda account: {"directory":True,"news":True})
    monkeypatch.setattr(work,"medbook_capability",lambda account:"network_read")
    monkeypatch.setattr(work,"_sync_user_has_perm",lambda account,key:account["medical_grant"])
    monkeypatch.setattr(medbooks,"_read_medbook_refs",lambda cur:([],[],[]))
    monkeypatch.setattr(medbooks,"medbook_issue_reasons",lambda book,*args:book.get("issues",[]))
    day=date.today()+timedelta(days=2)
    db=psycopg2.connect(dsn)
    try:
        with db,db.cursor(cursor_factory=RealDictCursor) as c:
            c.execute("""
                CREATE TEMP TABLE users(user_id bigint PRIMARY KEY, login text, position text,
                    restaurant_key text,is_fired bool DEFAULT false,is_super_admin bool DEFAULT false,
                    is_admin bool DEFAULT false,medical_grant bool DEFAULT false,medbook jsonb,citizenship_id bigint);
                CREATE TEMP TABLE web_sessions(token text PRIMARY KEY,user_id bigint);
                CREATE TEMP TABLE wokker_native_push_devices(session_key text,work_consent bool,expires_at timestamptz);
                CREATE TEMP TABLE restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
                CREATE TEMP TABLE schedule_day_publications(restaurant_key text,work_date date,revision integer,shifts jsonb);
                CREATE TEMP TABLE procurement_orders(batch_id bigint,restaurant_key text,cancelled_at timestamptz,created_by_territory bool);
                CREATE TEMP TABLE news(id bigint,status text,restaurant_key text);
                CREATE TEMP TABLE wokker_notification_medbook_state(opaque_ref text,generation int,expired bool,subject_user_id bigint);
                INSERT INTO restaurants VALUES ('a','Fixture A','open',4),('b','Fixture B','open',5);
                INSERT INTO users(user_id,login,position,restaurant_key)
                VALUES (1,'cook','Повар','a'),(2,'guest','Тайный гость','a'),
                    (3,'other','Повар','b'),(4,'tu1','Территориальный управляющий','a'),
                    (5,'tu2','Территориальный управляющий','b'),(6,'hr','HR','a'),(7,'nongrant','HR','a');
                UPDATE users SET medical_grant=true WHERE user_id=6;
                UPDATE users SET medbook='{"issues":["expired"]}' WHERE user_id=1;
                INSERT INTO web_sessions SELECT 's'||user_id,user_id FROM users;
                INSERT INTO wokker_native_push_devices SELECT token,true,now()+interval '1 hour' FROM web_sessions;
                INSERT INTO procurement_orders VALUES (9,'a',NULL,false);
                INSERT INTO news VALUES (10,'published','a');
                INSERT INTO wokker_notification_medbook_state VALUES (repeat('f',64),1,true,1);
            """)
            c.execute("INSERT INTO schedule_day_publications VALUES ('a',%s,2,'[]')",(day,))
            schedule=Event(Kind.SCHEDULE_PUBLISHED,f"pub:{restaurant_ref('a')}:{day}:2","a")
            order=Event(Kind.ORDER_SUBMITTED,f"order:9:{restaurant_ref('a')}","a")
            news=Event(Kind.NEWS_PUBLISHED,"news:10","a")
            med=Event(Kind.MEDBOOK_EXPIRED,"episode:"+"f"*64+":1")
            def check(e,u,session=None):return work.authorized_staff_device_draft(c,e,u,session or f"s{u}")
            assert check(schedule,1) and not check(schedule,3) and not check(schedule,2)
            assert check(order,4) and not check(order,5) and not check(order,1)
            assert check(news,1) and not check(news,3) and not check(news,2)
            assert check(med,6) and not check(med,7) and not check(med,4)
            c.execute("UPDATE users SET medbook=%s::jsonb WHERE user_id=1",('{"issues":[]}',))
            assert not check(med,6)  # Renewal prevents an old expired event being sent.
            c.execute("UPDATE users SET medbook=%s::jsonb WHERE user_id=1",('{"issues":["expired"]}',))
            c.execute("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='s6'")
            assert not check(med,6)
            c.execute("UPDATE wokker_native_push_devices SET work_consent=true WHERE session_key='s6'")
            assert check(med,6)
            assert not check(news,1,"s2")
            c.execute("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='s1'")
            assert not check(news,1)
            c.execute("UPDATE wokker_native_push_devices SET expires_at=now() WHERE session_key='s4'")
            assert not check(order,4)
            c.execute("UPDATE users SET is_fired=true WHERE user_id=6")
            assert not check(med,6)
            c.execute("UPDATE wokker_native_push_devices SET work_consent=true WHERE session_key='s1'")
            assert check(news,1)
            c.execute("UPDATE news SET status='draft'")
            assert not check(news,1)
            monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE","0")
            assert not check(schedule,1)
    finally:
        db.close()
