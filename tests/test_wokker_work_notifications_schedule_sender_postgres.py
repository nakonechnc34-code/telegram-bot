"""Synthetic staff Schedule send-admission boundary on dedicated loopback PostgreSQL."""
import json
import os
import secrets
from contextlib import closing
from pathlib import Path

import pytest

DSN = "postgresql://test@127.0.0.1:55472/schedule_sender_test"


def test_schedule_sender_is_private_deduped_and_revocation_aware(monkeypatch):
    if os.getenv("WOKKER_SCHEDULE_SENDER_TEST_DSN") != DSN:
        pytest.skip("requires dedicated disposable loopback Schedule sender database")
    import psycopg2
    from psycopg2.errors import InsufficientPrivilege
    from utils.wokker_notification_contract import restaurant_ref

    def execute(query, args=()):
        with closing(psycopg2.connect(DSN)) as conn, conn, conn.cursor() as c:
            c.execute(query, args)
            return c.fetchall() if c.description else None

    from contextlib import contextmanager
    @contextmanager
    def closing_conn(dsn):
        with closing(psycopg2.connect(dsn)) as connection, connection:
            yield connection

    def sender(query, args=()):
        with closing(psycopg2.connect(DSN)) as conn, conn, conn.cursor() as c:
            c.execute("SET LOCAL ROLE wokker_push_schedule_sender")
            c.execute(query, args)
            return c.fetchall()

    def install(name):
        execute((Path("docs/sql") / name).read_text())

    password = secrets.token_hex(24)
    execute("""
      CREATE ROLE wokker_push_schedule_definer NOLOGIN;
      CREATE ROLE wokker_push_schedule_sender LOGIN PASSWORD %s;
      CREATE TABLE users(user_id bigint PRIMARY KEY, login text, position text,
          restaurant_key text, is_fired bool NOT NULL DEFAULT false, is_super_admin bool NOT NULL DEFAULT false,
          office_employee bool NOT NULL DEFAULT false, is_admin bool NOT NULL DEFAULT false);
      CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint, last_used_at timestamptz NOT NULL DEFAULT now());
      CREATE TABLE restaurants(key text PRIMARY KEY,name text NOT NULL,force_status text, territory_manager_id bigint, hours text);
      CREATE TABLE positions(id integer PRIMARY KEY,name text,is_archived bool NOT NULL DEFAULT false);
      CREATE TABLE control_guest_identity_history(user_id bigint);
      CREATE TABLE schedule_days(restaurant_key text, work_date date, revision int, shifts jsonb, PRIMARY KEY(restaurant_key,work_date));
      CREATE TABLE schedule_day_publications(restaurant_key text,work_date date,revision int, shifts jsonb,published_by bigint,
          PRIMARY KEY(restaurant_key,work_date,revision));
      INSERT INTO restaurants(key,name,force_status) VALUES ('point-a','Fixture','open'),('point-b','Other Fixture','open');
      INSERT INTO positions (id,name) VALUES (10,'Холодный цех'),(11,'Горячий цех'),(12,'Управляющий смены'),(13,'Бухгалтер');
      INSERT INTO users (user_id,login,position,restaurant_key) VALUES
          (41,'cold1',' ХОЛОДНЫЙ  ЦЕХ ','point-a'),(42,'hot1','Горячий цех','point-a'),
          (43,'lead1','Управляющий смены','point-a'),(44,'other','Бухгалтер','point-a'),
          (45,'moved','Холодный цех','point-b'),(46,'wrongrole','Холодный цех','point-a'),
          (47,'declined','Холодный цех','point-a'),(48,'two_devices','Холодный цех','point-a'),
          (49,'guest_history','Холодный цех','point-a'),(50,'office','Холодный цех','point-a');
      UPDATE users SET office_employee=true WHERE user_id=50;
      INSERT INTO control_guest_identity_history VALUES (49);
      INSERT INTO web_sessions (token,user_id) SELECT 'session-'||u.user_id,u.user_id FROM users u;
      INSERT INTO web_sessions (token,user_id) VALUES ('session-48-second',48);
    """, (password,))
    install("wokker-native-push-pilot.sql")
    install("wokker-notification-outbox-draft.sql")
    install("wokker-notification-delivery-draft.sql")
    install("wokker-notification-position-policy-draft.sql")
    install("wokker-push-schedule-runtime-draft.sql")
    execute("""INSERT INTO wokker_native_push_devices(session_key,token_digest,provider_token,work_consent,installed,expires_at)
              SELECT token,lpad(row_number() OVER (ORDER BY token)::text,64,'0'),
                     'fixture_device_token:'||token, user_id<>47,14,now()+interval '1 hour' FROM web_sessions""")
    day, = execute("SELECT (clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date+1")[0]
    execute("INSERT INTO schedule_days(restaurant_key,work_date) VALUES ('point-a',%s)", (day,))

    def publish(rev, people):
        shifts = [{"employee_id": uid, "role_id": role, "start": 540, "end": 960} for uid,role in people]
        execute("INSERT INTO schedule_day_publications(restaurant_key,work_date,revision,shifts) VALUES ('point-a',%s,%s,%s::jsonb)",
                (day,rev,json.dumps(shifts)))
        return execute("""INSERT INTO wokker_notification_outbox(kind,occurrence,restaurant_key)
                       VALUES ('schedule.published',%s,'point-a') RETURNING id""",
                       (f"pub:{restaurant_ref('point-a')}:{day}:{rev}",))[0][0]

    take = "SELECT * FROM wokker_push_schedule.take_schedule()"
    finish = "SELECT wokker_push_schedule.finish_schedule(%s,%s,%s,%s)"
    old = publish(1,[(41,10)])
    assert sender(take) == []  # Empty start settings: no active schedule dispatch.
    execute("INSERT INTO wokker_push_schedule.settings VALUES (true,clock_timestamp(),%s)",(day,))
    assert sender(take) == []  # Fresh floor excludes the prior event.

    replaced = publish(2,[(41,10),(42,11)])
    active = publish(3,[(41,10),(42,11),(43,12),(44,13),(45,10),(46,12),(47,10),
                        (48,10),(49,10),(50,10)])
    execute("INSERT INTO wokker_push_policy.position_denials VALUES ('hot_shop','schedule.published')")
    with pytest.raises(InsufficientPrivilege):
        sender("SELECT provider_token FROM public.wokker_native_push_devices")
    with pytest.raises(InsufficientPrivilege):
        sender("UPDATE public.wokker_notification_deliveries SET state='accepted' RETURNING state")
    assert sender(take) == [(active,41,1,"fixture_device_token:session-41")]
    assert sender(finish,(active,41,1,"accepted")) == [("accepted",)]
    assert sender(finish,(active,41,1,"accepted")) == [(None,)]

    # Unsettled claim after a transport failure cannot send again.
    assert sender(take) == [(active,43,1,"fixture_device_token:session-43")]
    execute("UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second' WHERE user_id=43")
    assert sender(take) == []
    assert execute("SELECT state FROM wokker_notification_deliveries WHERE user_id=43") == [("uncertain",)]
    assert sender(take) == []
    assert execute("SELECT count(*) FROM wokker_notification_recipient_claims WHERE outbox_id IN (%s,%s)",(old,replaced)) == [(0,)]

    # A matrix denial alone never allows a different position or foreign shift.
    execute("DELETE FROM wokker_push_policy.position_denials")
    execute("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='session-42'")
    assert sender(take) == []
    execute("UPDATE wokker_native_push_devices SET work_consent=true WHERE session_key='session-42'")
    assert sender(take) == [(active,42,1,"fixture_device_token:session-42")]

    other = execute("""INSERT INTO wokker_notification_outbox(kind,occurrence)
                   VALUES ('news.published','news:1') RETURNING id""")[0][0]
    execute("INSERT INTO wokker_notification_recipient_claims(outbox_id,user_id) VALUES (%s,41)",(other,))
    execute("""INSERT INTO wokker_notification_deliveries
           (outbox_id,user_id,state,generation,attempts,expires_at,lease_until)
           VALUES (%s,41,'sending',1,1,now()+interval '1 hour',now()+interval '30 sec')""",(other,))
    assert sender(finish,(other,41,1,"accepted")) == [(None,)]
    assert execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s",(other,)) == [("sending",)]

    # Full aiohttp lifecycle on a real role/pool and stub Firebase transport.
    import asyncio
    import asyncpg
    from aiohttp import web
    from utils.wokker_fcm_work_sender import Result
    from utils.wokker_notification_delivery import ProviderOutcome
    from utils.wokker_notification_schedule_startup import (
        _admit, _DATABASE, _DSN, _EMAIL, _GATES, schedule_notification_startup,
    )

    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setenv("ADMIN_PASSWORD", "synthetic-roster-runner-password")
    from routes import wokker_work_notifications as work
    from utils import schedule_repository
    from utils.wokker_notification_contract import SCHEDULE_ENQUEUE_FLAG

    monkeypatch.setattr(schedule_repository, "get_conn", lambda: closing_conn(DSN))
    monkeypatch.setattr(work, "get_conn", lambda: closing_conn(DSN))
    monkeypatch.setenv(SCHEDULE_ENQUEUE_FLAG, "1")
    monkeypatch.setenv("WOKKER_WORK_PUSH_STAFF_DELIVERY", "1")
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", day.isoformat())
    execute("INSERT INTO users(user_id,login,position,is_super_admin) VALUES (51,'fixture-owner','',true)")
    execute("UPDATE users SET position='Холодный цех' WHERE user_id=41")
    draft = json.dumps([{"employee_id": 41,"role_id": 10,"start": 540,"end": 960}])
    execute("UPDATE schedule_days SET revision=4,shifts=%s::jsonb WHERE restaurant_key='point-a'", (draft,))
    assert schedule_repository.publish_day(51, "point-a", day, 4) == {"revision": 4, "published": True}
    assert schedule_repository.publish_day(51, "point-a", day, 4) == {"revision": 4, "published": False}
    [(active_worker,)] = execute("SELECT id FROM wokker_notification_outbox WHERE occurrence=%s",
                                 (f"pub:{restaurant_ref('point-a')}:{day}:4",))
    execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    calls = []

    async def exercise():
        pool = await asyncpg.create_pool(
            user="wokker_push_schedule_sender", password=password, database="schedule_sender_test",
            host="127.0.0.1", port=55472, min_size=1, max_size=1,
        )
        assert await _admit(pool, "schedule_sender_test")
        assert not await _admit(pool, "wrong_database")
        execute("GRANT SELECT (login) ON public.users TO wokker_push_schedule_sender")
        assert not await _admit(pool, "schedule_sender_test")
        execute("REVOKE SELECT (login) ON public.users FROM wokker_push_schedule_sender")

        ready = asyncio.Event()
        sleeping = asyncio.Event()
        async def open_pool(dsn, database, _env):
            assert (dsn, database) == ("separate-fixture", "schedule_sender_test")
            return pool

        async def prepare(project, email, *, env):
            assert (project, email) == ("wokker-62b62", "fixture@example.test")
            async def send(token):
                # See the committed fence from an independently opened session.
                state = execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s",
                                (active_worker,))
                assert state == [("sending",)]
                calls.append(token)
                return Result(ProviderOutcome.ACCEPTED)
            return send

        wait_count = 0
        async def wait(_seconds):
            nonlocal wait_count
            wait_count += 1
            if wait_count > 1:
                ready.set()
                await sleeping.wait()

        app = web.Application()
        env = {**dict.fromkeys(_GATES, "1"), _DSN: "separate-fixture",
               _DATABASE: "schedule_sender_test", _EMAIL: "fixture@example.test"}
        app.cleanup_ctx.append(schedule_notification_startup(env=env, open_pool=open_pool, prepare=prepare, wait=wait))
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            await asyncio.wait_for(ready.wait(), timeout=6)
        finally:
            await runner.cleanup()
        assert pool.is_closing()

    asyncio.run(exercise())
    assert calls == ["fixture_device_token:session-41"]
    assert execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s",
                   (active_worker,)) == [("accepted",)]
    assert execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s",
                   (other,)) == [("sending",)]

    assert work.read_staff_delivery("session-41",41,active_worker) == {
        "notice": str(active_worker),"target": "personal_schedule","day": day.isoformat(),"shifts": [[540,960]],
    }
    assert work.read_staff_delivery("session-42",42,active_worker) is None
