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
                CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL,last_used_at timestamptz NOT NULL DEFAULT now());
                CREATE TABLE restaurants(key text PRIMARY KEY,name text,force_status text);
                CREATE TABLE schedule_day_publications(restaurant_key text,work_date date,revision integer,shifts jsonb);
                INSERT INTO users(user_id,login,position,restaurant_key) VALUES (21,'fixture01','Повар','fixture-point');
                INSERT INTO web_sessions(token,user_id) VALUES ('fixture-session',21);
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
            c.execute("INSERT INTO web_sessions(token,user_id) VALUES ('fixture-other-session',21)")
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

        import asyncpg
        from utils import wokker_notification_async_runtime as async_runtime
        from utils import wokker_notification_authorization as async_policy
        monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_ORDERS","1")
        monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS","1")
        async_schedule=publish(8)
        with connect() as db,db.cursor() as c:
            c.execute("""
                ALTER TABLE restaurants ADD COLUMN territory_manager_id bigint;
                UPDATE restaurants SET territory_manager_id=22 WHERE key='fixture-point';
                INSERT INTO users(user_id,login,position,restaurant_key)
                    VALUES (22,'fixture02','Территориальный управляющий','fixture-point');
                INSERT INTO web_sessions(token,user_id) VALUES ('fixture-tu',22);
                CREATE TABLE procurement_orders(batch_id bigint,restaurant_key text,cancelled_at timestamptz,created_by_territory bool);
                CREATE TABLE news(id bigint,status text,restaurant_key text);
                INSERT INTO procurement_orders VALUES (30,'fixture-point',NULL,false);
                INSERT INTO news VALUES (31,'published','fixture-point'),(32,'published','fixture-point');
            """)
            async_order=enqueue(c,Event(Kind.ORDER_SUBMITTED,
                              f"order:30:{restaurant_ref('fixture-point')}","fixture-point"))
            async_news=enqueue(c,Event(Kind.NEWS_PUBLISHED,"news:31","fixture-point"))
            revoked_news=enqueue(c,Event(Kind.NEWS_PUBLISHED,"news:32","fixture-point"))
        assert tokens.register("fixture-tu",22,4102444800,"fixture_tu_token_abcdefghijklmnopqrstuvwxyz",12,True)

        async def try_async_sources():
            pool=await asyncpg.create_pool(dsn,min_size=1,max_size=3,
                                            server_settings={"search_path":schema+",pg_catalog"})
            calls=[]
            event_id=None
            async def accept(token):
                expected="fixture_tu_token_abcdefghijklmnopqrstuvwxyz" if event_id==async_order else "fixture_token_abcdefghijklmnopqrstuvwxyz"
                if token!=expected:
                    pytest.fail("provider target did not match the single authorized fixture")
                async with pool.acquire() as conn,conn.transaction():
                    state=await conn.fetchval("SELECT state FROM wokker_notification_deliveries "
                                              "WHERE outbox_id=$1 FOR UPDATE NOWAIT",event_id)
                    assert state=="sending"
                calls.append(event_id)
                return SimpleNamespace(outcome=durable.ProviderOutcome.ACCEPTED,retry_after_seconds=None)
            try:
                assert not (await async_runtime.stage_async_page(pool)).staged
                from config import SESSION_TTL_DAYS
                async with pool.acquire() as conn:
                    async with conn.transaction():
                        await conn.execute("UPDATE web_sessions SET last_used_at=now()-$1::int*interval '1 day' "
                                           "WHERE token='fixture-session'", SESSION_TTL_DAYS)
                        assert await async_policy.approved_registration(
                            conn, Event(Kind.NEWS_PUBLISHED, "news:31", "fixture-point"), 21,
                        ) is None
                        await conn.execute("UPDATE web_sessions SET last_used_at=now() WHERE token='fixture-session'")
                first=await async_runtime.stage_async_page(pool,after_event=async_schedule-1,limit=1,enabled=True)
                assert (first.event_id,first.next_account,first.staged)==(async_schedule,21,1)
                resumed=await async_runtime.stage_async_page(pool,resume_event=async_schedule,after_account=21,
                                                              limit=1,enabled=True)
                assert resumed.next_account is None and resumed.staged==0
                concurrent=await asyncio.gather(*[async_runtime.stage_async_page(pool,resume_event=async_order,
                                                                             enabled=True) for _ in range(2)])
                assert sorted(page.staged for page in concurrent)==[0,1]
                # One page cannot starve later event IDs; submitted News stage separately.
                for later in (async_news,revoked_news):
                    # Remove TU opt-in solely in this fixture before broader News staging.
                    async with pool.acquire() as conn:
                        await conn.execute("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='fixture-tu'")
                    assert (await async_runtime.stage_async_page(pool,resume_event=later,enabled=True)).staged==1
                    async with pool.acquire() as conn:
                        await conn.execute("UPDATE wokker_native_push_devices SET work_consent=true WHERE session_key='fixture-tu'")
                for event_id in (async_schedule,async_order,async_news):
                    result=await async_runtime.run_async_leases(pool,event_id,authorize=async_policy.authorize_live_device,
                                                                 sender=accept,enabled=True)
                    assert result.outcomes==("accepted",)
                async with pool.acquire() as conn:
                    await conn.execute("UPDATE news SET status='draft' WHERE id=32")
                event_id=revoked_news
                result=await async_runtime.run_async_leases(pool,event_id,authorize=async_policy.authorize_live_device,
                                                             sender=accept,enabled=True)
                assert result.authorized==0 and calls==[async_schedule,async_order,async_news]
                async with pool.acquire() as conn:
                    assert await conn.fetchval("SELECT state FROM wokker_notification_deliveries WHERE outbox_id=$1",event_id)=="suppressed"
                from utils import wokker_notification_async_supervisor as async_supervisor
                with connect() as db,db.cursor() as c:
                    c.execute("INSERT INTO news VALUES (33,'published','fixture-point')")
                    supervisor_news=enqueue(c,Event(Kind.NEWS_PUBLISHED,"news:33","fixture-point"))
                    c.execute("UPDATE wokker_native_push_devices SET work_consent=false WHERE session_key='fixture-tu'")
                    c.execute("UPDATE wokker_notification_supervisor SET after_event=%s", (revoked_news,))
                entered, release = asyncio.Event(), asyncio.Event()
                async def concurrent_sender(token):
                    entered.set()
                    await release.wait()
                    return await accept(token)
                event_id=supervisor_news
                assert await async_supervisor.run_cycle(pool,sender=concurrent_sender)=="disabled"
                task=asyncio.create_task(async_supervisor.run_cycle(pool,sender=concurrent_sender,enabled=True))
                try:
                    await asyncio.wait_for(entered.wait(),timeout=5)
                    assert await async_supervisor.run_cycle(pool,sender=accept,enabled=True)=="busy"
                finally:
                    release.set()
                    assert await task=="processed"
                # A fresh invocation resumes durable state. Reset the scan to inspect replay.
                assert await async_supervisor.run_cycle(pool,sender=accept,enabled=True)=="sweep_complete"
                async with pool.acquire() as conn:
                    await conn.execute("UPDATE wokker_notification_supervisor SET after_event=$1",revoked_news)
                assert await async_supervisor.run_cycle(pool,sender=accept,enabled=True)=="processed"
                assert calls==[async_schedule,async_order,async_news,supervisor_news]

                from aiohttp import web
                from utils.wokker_notification_aiohttp import register_notification_lifecycle

                scheduled=publish(9)
                with connect() as db,db.cursor() as c:
                    c.execute("INSERT INTO procurement_orders VALUES (34,'fixture-point',NULL,false)")
                    c.execute("INSERT INTO news VALUES (35,'published','fixture-point')")
                    ordered=enqueue(c,Event(Kind.ORDER_SUBMITTED,
                                    f"order:34:{restaurant_ref('fixture-point')}","fixture-point"))
                    published=enqueue(c,Event(Kind.NEWS_PUBLISHED,"news:35","fixture-point"))
                    c.execute("UPDATE wokker_native_push_devices SET work_consent=true WHERE session_key='fixture-tu'")
                    c.execute("UPDATE wokker_notification_supervisor SET after_event=%s", (supervisor_news,))

                targets=[]
                async def fake_provider(token):
                    targets.append(token)
                    return SimpleNamespace(outcome=durable.ProviderOutcome.ACCEPTED,retry_after_seconds=None)

                events=[scheduled,ordered,published]
                async def delivery_counts():
                    async with pool.acquire() as conn:
                        rows=await conn.fetch("""SELECT outbox_id,count(*) AS accepted
                            FROM wokker_notification_deliveries
                            WHERE outbox_id=ANY($1::bigint[]) AND state='accepted'
                            GROUP BY outbox_id ORDER BY outbox_id""",events)
                    return [(row["outbox_id"],row["accepted"]) for row in rows]

                default_app=web.Application()
                register_notification_lifecycle(default_app,pool=pool,sender=fake_provider)
                assert not default_app.cleanup_ctx
                disabled=web.AppRunner(default_app)
                await disabled.setup()
                await disabled.cleanup()
                assert await delivery_counts()==[] and not targets

                async def boot():
                    app=web.Application()
                    register_notification_lifecycle(app,enabled=True,pool=pool,sender=fake_provider,interval=0.02)
                    active=web.AppRunner(app)
                    await active.setup()
                    return active

                active=await boot()
                try:
                    async def wait_for_all():
                        while await delivery_counts()!=[(scheduled,1),(ordered,1),(published,2)]:
                            await asyncio.sleep(0.02)
                    await asyncio.wait_for(wait_for_all(),timeout=10)
                finally:
                    await active.cleanup()
                assert targets.count("fixture_tu_token_abcdefghijklmnopqrstuvwxyz")==2
                assert targets.count("fixture_token_abcdefghijklmnopqrstuvwxyz")==2
                assert len(targets)==4
                assert not any(task.get_name()=="work-notification-supervisor" for task in asyncio.all_tasks())
            finally:
                await pool.close()
        asyncio.run(try_async_sources())
    finally:
        try:
            with control,control.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        finally:
            control.close()
