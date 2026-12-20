"""Does not run against an existing deployment. Dedicated loopback CI DB only."""
from contextlib import contextmanager
from datetime import date, timedelta
import os
from pathlib import Path

import pytest


def test_real_postgresql_claim_dedupe_and_revoked_recipient(monkeypatch):
    dsn=os.getenv("WOKKER_WORK_CI_DSN")
    if dsn != "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci":
        pytest.skip("requires dedicated disposable work notifications PostgreSQL service")
    import psycopg2
    from routes import wokker_native_push as release
    from routes import wokker_work_notifications as work
    from utils.wokker_notification_contract import Event, Kind, enqueue, restaurant_ref
    @contextmanager
    def conn():
        db=psycopg2.connect(dsn)
        try:
            with db:
                yield db
        finally:
            db.close()
    for module in (release,work):
        monkeypatch.setattr(module,"get_conn",conn)
    monkeypatch.setattr(work,"home_access",lambda user: {"directory":True})
    monkeypatch.setenv("WOKKER_WORK_PUSH_ENABLED","1")
    monkeypatch.setenv("WOKKER_WORK_PUSH_LOGINS","fixture01,fixture02")
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE","1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START","2026-01-01")
    day=date.today()+timedelta(days=2)
    with conn() as db, db.cursor() as cur:
        cur.execute("""
            CREATE TABLE users (user_id bigint PRIMARY KEY, login text, position text, restaurant_key text,
                is_fired bool DEFAULT false, is_super_admin bool DEFAULT false, office_employee boolean DEFAULT false);
            CREATE TABLE web_sessions (token text PRIMARY KEY, user_id bigint NOT NULL,last_used_at timestamptz NOT NULL DEFAULT now());
            CREATE TABLE restaurants (key text PRIMARY KEY, name text, force_status text);
            CREATE TABLE positions (id int PRIMARY KEY, name text, is_archived bool DEFAULT false);
            CREATE TABLE control_guest_identity_history (user_id bigint NOT NULL);
            CREATE TABLE schedule_days (restaurant_key text,work_date date);
            CREATE TABLE schedule_day_publications (restaurant_key text,work_date date,revision integer,shifts jsonb);
            INSERT INTO users (user_id,login,position,restaurant_key) VALUES
                (21,'fixture01','Холодный цех','point-a'), (22,'fixture02','Горячий цех','point-b');
            INSERT INTO positions (id,name) VALUES (31,'Холодный цех'),(32,'Горячий цех');
            INSERT INTO web_sessions(token,user_id) VALUES ('session-a',21),('session-b',22);
            INSERT INTO restaurants VALUES ('point-a','Fixture A','open'),('point-b','Fixture B','open');
        """)
        cur.execute(Path("docs/sql/wokker-native-push-pilot.sql").read_text())
        cur.execute(Path("docs/sql/wokker-notification-outbox-draft.sql").read_text())
        cur.execute("INSERT INTO schedule_days VALUES ('point-a',%s)", (day,))
        cur.execute("INSERT INTO schedule_day_publications VALUES ('point-a',%s,2,%s::jsonb)",
                    (day,'[{"employee_id":21,"role_id":31,"start":540,"end":1020},{"employee_id":22,"role_id":32,"start":600,"end":1080}]'))
        event=Event(Kind.SCHEDULE_PUBLISHED,f"pub:{restaurant_ref('point-a')}:{day.isoformat()}:2","point-a")
        notice=enqueue(cur,event)
        assert notice and enqueue(cur,event) is None
    future=4102444800
    assert release.register("session-a",21,future,"fixture_device_token:user21",7,True)
    assert release.register("session-b",22,future,"fixture_device_token:user22",7,True)
    sent=[]
    send=lambda token,data:sent.append((token,data))
    assert work.read_current("session-a",21) is None
    assert work.dispatch_fixture(send)==1
    assert sent==[("fixture_device_token:user21",{"kind":"work_event"})]
    assert work.dispatch_fixture(send)==0
    assert work.read_current("session-a",21)=={"notice":str(notice)}
    assert work.read_current("session-a",21,notice)["shifts"]==[[540,1020]]
    assert work.read_current("session-a",21,notice+1) is None
    assert work.read_current("session-b",22,notice) is None
    # Several pages of unclaimable candidates precede the next eligible one.
    with conn() as db, db.cursor() as cur:
        for revision in range(10, 17):
            event = Event(Kind.SCHEDULE_PUBLISHED,
                          f"pub:{restaurant_ref('point-b')}:{day.isoformat()}:{revision}", "point-b")
            assert enqueue(cur, event)
        cur.execute("INSERT INTO schedule_day_publications VALUES ('point-a',%s,3,%s::jsonb)",
                    (day, '[{"employee_id":21,"role_id":31,"start":540,"end":1020}]'))
        event = Event(Kind.SCHEDULE_PUBLISHED, f"pub:{restaurant_ref('point-a')}:{day.isoformat()}:3", "point-a")
        later_notice = enqueue(cur, event)
    cursor = None
    for page in range(10):
        claims, continuation = work.claim_delivery_page(cursor, limit=1, scan_limit=2)
        if claims:
            break
        assert continuation is not None and continuation != cursor
        cursor = continuation
    assert page > 0
    assert claims == [("session-a", 21, later_notice, "fixture_device_token:user21")]

    # Replacing a device registration in the same session keeps the account
    # authorized but must not send to the token originally selected.
    assert release.register("session-a",21,future,"fixture_device_token:replacement21",7,True)
    assert work.read_latest("session-a", 21, later_notice) == "personal_schedule"
    assert work.dispatch_fixture(send, batch=lambda: claims) == 0
    assert len(sent) == 1

    # Regular Android delivery does not require the pilot list; only a
    # currently authorized, consented account can open its real delivery.
    assert work.read_staff_delivery("session-a",21,later_notice) is None
    monkeypatch.setenv("WOKKER_WORK_PUSH_STAFF_DELIVERY","1")
    monkeypatch.delenv("WOKKER_WORK_PUSH_LOGINS")
    assert release.register("session-a",21,future,"fixture_device_token:replacement21",12,True)
    with conn() as db,db.cursor() as cur:
        cur.execute(Path("docs/sql/wokker-notification-delivery-draft.sql").read_text())
        cur.execute("""INSERT INTO wokker_notification_deliveries(outbox_id,user_id,expires_at)
                       VALUES (%s,21,now()+interval '1 hour')""", (later_notice,))
    assert work.read_staff_delivery("session-a",21,later_notice) is None
    with conn() as db,db.cursor() as cur:
        cur.execute("""UPDATE wokker_notification_deliveries SET state='sending', attempts=1,
                       generation=1,lease_until=now()+interval '30 seconds'""")
    assert work.read_staff_delivery("session-a",21)=={"notice":str(later_notice)}
    assert work.read_staff_delivery("session-a",21,later_notice)["shifts"]==[[540,1020]]
    assert work.read_staff_delivery("session-b",22,later_notice) is None
    assert release.register("session-a",21,future,"fixture_device_token:replacement21",12,False)
    assert work.read_staff_delivery("session-a",21,later_notice) is None
    assert release.register("session-a",21,future,"fixture_device_token:replacement21",12,True)
    with conn() as db,db.cursor() as cur:
        cur.execute("UPDATE wokker_notification_deliveries SET state='accepted',lease_until=NULL")
        cur.execute("UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE token='session-a'")
    assert work.read_staff_delivery("session-a",21,later_notice) is None
    with conn() as db,db.cursor() as cur:
        cur.execute("UPDATE web_sessions SET last_used_at=now() WHERE token='session-a'")
    assert work.read_staff_delivery("session-a",21,later_notice)["shifts"]==[[540,1020]]
    with conn() as db,db.cursor() as cur:
        cur.execute("UPDATE users SET restaurant_key='point-b' WHERE user_id=21")
    assert work.read_current("session-a",21,notice) is None
    assert work.read_staff_delivery("session-a",21,later_notice) is None
    with conn() as db,db.cursor() as cur:
        cur.execute("DELETE FROM web_sessions WHERE token='session-a'")
    assert work.read_current("session-a",21,notice) is None
