from contextlib import contextmanager
from datetime import date,timedelta
import os
from pathlib import Path
from uuid import uuid4

import pytest

from utils import wokker_notification_delivery as durable
from utils import wokker_notification_runner_draft as runner


def test_non_ci_database_fails_before_simulation(monkeypatch):
    monkeypatch.setenv("WOKKER_WORK_CI_DSN","postgresql://not-a-fixture.example/work")
    with pytest.raises(RuntimeError,match="dry_run_requires_disposable_postgres"):
        runner.simulate_page("runner_"+"a"*32,lambda _: pytest.fail("called outside CI"))


def test_synthetic_runner_atomic_stage_live_consent_and_no_lock_at_sink(monkeypatch):
    dsn=os.getenv("WOKKER_WORK_CI_DSN")
    if dsn!="postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci":
        pytest.skip("requires dedicated disposable work notifications PostgreSQL service")
    import psycopg2
    from psycopg2 import sql
    from routes import wokker_native_push as tokens
    from routes import wokker_work_notifications as policy
    from utils.wokker_notification_contract import Event,Kind,enqueue,restaurant_ref

    schema="runner_"+uuid4().hex
    @contextmanager
    def connect():
        with runner._fixture_connection(schema) as db:
            yield db
    control=psycopg2.connect(dsn)
    try:
        with control,control.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        monkeypatch.setenv("WOKKER_WORK_PUSH_ENABLED","1")
        monkeypatch.setenv("WOKKER_WORK_PUSH_LOGINS","fixture01")
        monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE","1")
        monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START","2026-01-01")
        monkeypatch.setattr(policy,"home_access",lambda account: {"directory":True})
        monkeypatch.setattr(tokens,"get_conn",connect)
        with connect() as db,db.cursor() as cur:
            cur.execute("""
                CREATE TABLE users(user_id bigint PRIMARY KEY, login text, position text,
                  restaurant_key text,is_fired bool DEFAULT false,is_super_admin bool DEFAULT false);
                CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL);
                CREATE TABLE restaurants(key text PRIMARY KEY,name text,force_status text);
                CREATE TABLE schedule_day_publications(restaurant_key text,work_date date,revision integer,shifts jsonb);
                INSERT INTO users(user_id,login,position,restaurant_key) VALUES (21,'fixture01','Повар','fixture-point');
                INSERT INTO web_sessions VALUES ('fixture-session',21);
                INSERT INTO restaurants VALUES ('fixture-point','Fixture','open');
            """)
            for filename in ("wokker-native-push-pilot.sql","wokker-notification-outbox-draft.sql",
                             "wokker-notification-delivery-draft.sql"):
                cur.execute(Path("docs/sql",filename).read_text())

        day=date.today()+timedelta(days=2)
        def publish(revision):
            with connect() as db,db.cursor() as cur:
                cur.execute("INSERT INTO schedule_day_publications VALUES ('fixture-point',%s,%s,%s::jsonb)",
                            (day,revision,'[{"employee_id":21,"start":540,"end":1020}]'))
                return enqueue(cur,Event(Kind.SCHEDULE_PUBLISHED,
                         f"pub:{restaurant_ref('fixture-point')}:{day.isoformat()}:{revision}","fixture-point"))
        def register(consent):
            assert tokens.register("fixture-session",21,4102444800,"fixture_token_abcdefghijklmnopqrstuvwxyz",12,consent)

        register(True)
        first=publish(1)
        with monkeypatch.context() as context:
            context.setattr(durable,"stage",lambda *args:False)
            with pytest.raises(RuntimeError,match="delivery_staging_did_not_commit"):
                runner.simulate_page(schema,lambda _: pytest.fail("called after rolling back stage"))
        with connect() as db,db.cursor() as cur:
            cur.execute("SELECT count(*) FROM wokker_notification_recipient_claims")
            assert cur.fetchone()[0]==0

        sent=[]
        def accept(hint):
            assert hint=={"kind":"work_event"}
            with connect() as db,db.cursor() as cur:
                cur.execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s FOR UPDATE NOWAIT",(first,))
                assert cur.fetchone()[0]=="sending"
                cur.execute("SELECT user_id FROM users WHERE user_id=21 FOR UPDATE NOWAIT")
                assert cur.fetchone()[0]==21
            sent.append(hint)
            return durable.ProviderOutcome.ACCEPTED

        assert runner.simulate_page(schema,accept)["outcomes"]==("accepted",)
        assert runner.simulate_page(schema,accept)["outcomes"]==()
        assert len(sent)==1

        second=publish(2)
        select=policy.claim_delivery_page
        def stage_then_revoke(*args,**kwargs):
            result=select(*args,**kwargs)
            register(False)
            return result
        with monkeypatch.context() as context:
            context.setattr(policy,"claim_delivery_page",stage_then_revoke)
            assert runner.simulate_page(schema,accept)["outcomes"]==()
        with connect() as db,db.cursor() as cur:
            cur.execute("SELECT state,attempts FROM wokker_notification_deliveries WHERE outbox_id=%s",(second,))
            assert cur.fetchone()==("suppressed",0)
        assert len(sent)==1

        register(True)
        publish(3)
        def timeout(hint):
            assert hint=={"kind":"work_event"}
            sent.append(hint)
            raise TimeoutError("synthetic transport timeout")
        assert runner.simulate_page(schema,timeout)["outcomes"]==("uncertain",)
        assert runner.simulate_page(schema,timeout)["outcomes"]==()
        assert len(sent)==2

        from types import SimpleNamespace
        import asyncio
        from utils import wokker_notification_manual_batch as manual
        manual_event=publish(4)
        handoffs=[]
        async def mock_sender(token):
            assert token=="fixture_token_abcdefghijklmnopqrstuvwxyz"
            with connect() as db,db.cursor() as c:
                c.execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s FOR UPDATE NOWAIT",(manual_event,))
                assert c.fetchone()[0]=="sending"
            handoffs.append("one")
            return SimpleNamespace(outcome=durable.ProviderOutcome.ACCEPTED,retry_after_seconds=None)
        async def run(env):
            return await manual.run_once(manual_event,connection=connect,prepared_sender=mock_sender,env=env)
        assert not asyncio.run(run({})).authorized
        with connect() as db,db.cursor() as c:
            c.execute("INSERT INTO web_sessions VALUES ('fixture-other-session',21)")
        assert tokens.register("fixture-other-session",21,4102444800,"fixture_other_token_abcdefghijklmnopqrstuvwxyz",12,True)
        enabled={"WOKKER_WORK_NOTIFICATION_MANUAL_BATCH":"1"}
        assert not asyncio.run(run(enabled)).authorized
        with connect() as db,db.cursor() as c:
            c.execute("DELETE FROM web_sessions WHERE token='fixture-other-session'")
        assert asyncio.run(run(enabled)).provider_outcomes==("accepted",)
        assert not asyncio.run(run(enabled)).authorized
        assert handoffs==["one"]

        drift_event=publish(5)
        real_acquire=durable.acquire
        def drift(cur,*args,**kwargs):
            result=real_acquire(cur,*args,**kwargs)
            with connect() as db,db.cursor() as other:
                other.execute("UPDATE users SET restaurant_key='other-point' WHERE user_id=21")
            return result
        with monkeypatch.context() as context:
            context.setattr(durable,"acquire",drift)
            drift_result=asyncio.run(manual.run_once(drift_event,connection=connect,prepared_sender=mock_sender,env=enabled))
        assert not drift_result.authorized and handoffs==["one"]
        with connect() as db,db.cursor() as c:
            c.execute("SELECT state,attempts FROM wokker_notification_deliveries WHERE outbox_id=%s",(drift_event,))
            assert c.fetchone()==("suppressed",0)

        from utils import wokker_notification_supervisor_draft as supervisor
        with connect() as db,db.cursor() as c:
            c.execute(Path("docs/sql/wokker-notification-supervisor-draft.sql").read_text())
            c.execute("UPDATE users SET restaurant_key='fixture-point' WHERE user_id=21")
            c.execute("UPDATE wokker_notification_supervisor SET after_event=%s",(drift_event,))
            assert enqueue(c,Event(Kind.MEDBOOK_EXPIRED,"episode:"+"a"*64+":1"))
        monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS","1")
        supervisor_event=publish(6)
        next_event=publish(7)
        env={"WOKKER_WORK_NOTIFICATION_MANUAL_BATCH":"1","WOKKER_WORK_NOTIFICATION_SUPERVISOR":"1"}
        supervisor_sends=[]
        async def supervised_sink(token):
            assert token=="fixture_token_abcdefghijklmnopqrstuvwxyz"
            assert await supervisor.run_cycle(connection=connect,prepared_sender=supervised_sink,env=env)=="busy"
            with connect() as db,db.cursor() as c:
                c.execute("SELECT generation FROM wokker_notification_supervisor FOR UPDATE NOWAIT")
                assert c.fetchone()[0]>0
            supervisor_sends.append("once")
            return SimpleNamespace(outcome=durable.ProviderOutcome.ACCEPTED,retry_after_seconds=None)
        async def cycle(configuration):
            return await supervisor.run_cycle(connection=connect,prepared_sender=supervised_sink,env=configuration)
        assert asyncio.run(cycle({}))=="disabled"
        assert asyncio.run(cycle(env))=="processed"  # Revision 6 is superseded, no sends.
        with connect() as db,db.cursor() as c:
            c.execute("SELECT after_event FROM wokker_notification_supervisor")
            assert c.fetchone()[0]==supervisor_event
        assert asyncio.run(cycle(env))=="processed"
        assert supervisor_sends==["once"]
        assert asyncio.run(cycle(env))=="sweep_complete"
        with connect() as db,db.cursor() as c:
            c.execute("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=%s",(next_event,))
            assert c.fetchone()==("accepted",)
    finally:
        try:
            with control,control.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        finally:
            control.close()
