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
                CREATE TEMP TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz NOT NULL DEFAULT now());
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
                INSERT INTO web_sessions(token,user_id) SELECT 's'||user_id,user_id FROM users;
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

            # Transactional projection uses the same canonical ACL, without the
            # pilot allowlist, and does not transfer a token to the caller.
            from utils import wokker_notification_authorization as independent
            monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE","1")
            monkeypatch.setattr(work,"home_access",lambda account: {
                "news":independent.native_staff_access(account),
                "directory":independent.native_staff_access(account)})
            c.execute("UPDATE news SET status='published'")
            c.execute("UPDATE wokker_native_push_devices SET expires_at=now()+interval '1 hour' WHERE session_key='s4'")
            for event,uid in ((schedule,1),(schedule,3),(order,4),(order,5),(news,1),(news,2),(news,3)):
                assert independent.admit(c,event,uid,f"s{uid}")==check(event,uid)
            assert not independent.admit(c,med,6,"s6")
            from config import SESSION_TTL_DAYS
            c.execute("UPDATE web_sessions SET last_used_at=now()-%s*interval '1 day' WHERE token='s1'",
                      (SESSION_TTL_DAYS,))
            assert not independent.admit(c,news,1,"s1")
            c.execute("UPDATE web_sessions SET last_used_at=now() WHERE token='s1'")
            assert independent.admit(c,news,1,"s1")
            c.execute("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='s1'")
            assert not independent.admit(c,news,1,"s1")

            # Real minimal DB role: read permissions alone intentionally do
            # not grant row-lock admission on users/sessions/device tables.
            from psycopg2 import sql
            from psycopg2.errors import InsufficientPrivilege
            c.execute("SELECT nspname FROM pg_namespace WHERE oid=pg_my_temp_schema()")
            namespace=c.fetchone()["nspname"]
            role=sql.Identifier("wokker_ci_notify_readonly")
            c.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(role))
            c.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(namespace),role))
            for table,cols in (("users","user_id,login,position,restaurant_key,is_fired,is_super_admin"),
                               ("web_sessions","token,user_id,last_used_at"),
                               ("wokker_native_push_devices","session_key,work_consent,expires_at")):
                c.execute(sql.SQL("GRANT SELECT ({}) ON {}.{} TO {}").format(
                    sql.SQL(cols),sql.Identifier(namespace),sql.Identifier(table),role))
            c.execute("SAVEPOINT verify_minimal_access")
            c.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
            c.execute(sql.SQL("SELECT user_id FROM {}.users WHERE user_id=1").format(sql.Identifier(namespace)))
            assert c.fetchone()["user_id"]==1
            with pytest.raises(InsufficientPrivilege):
                independent.admit(c,news,1,"s1")
            c.execute("ROLLBACK TO SAVEPOINT verify_minimal_access")
            c.execute(sql.SQL("DROP OWNED BY {}").format(role))
            c.execute(sql.SQL("DROP ROLE {}").format(role))
    finally:
        db.close()
