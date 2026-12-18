import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web

from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES
from utils.wokker_notification_delivery import ProviderOutcome
from utils.wokker_notification_news_runtime import run_news_cycle
from utils.wokker_notification_startup import notification_startup


@pytest.mark.parametrize("commit_ok,outcome,wanted", [
    (True,ProviderOutcome.ACCEPTED,"accepted"),
    (True,ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION,"rejected"),
    (True,ProviderOutcome.UNCERTAIN,"uncertain"),
    (False,ProviderOutcome.ACCEPTED,None),
])
def test_news_runner_never_sends_before_commit(commit_ok,outcome,wanted):
    async def verify():
        committed = False
        token = "synthetic_registration_token"
        class Connection:
            fetchrow = AsyncMock(return_value=dict(outbox_id=11,user_id=21,generation=3,provider_token=token))
            fetchval = AsyncMock(return_value=wanted)

            @asynccontextmanager
            async def transaction(self, *, isolation):
                nonlocal committed
                assert isolation == "read_committed"
                yield
                if not commit_ok:
                    raise RuntimeError("local test: commit unknown")
                committed = True

        class Pool:
            @asynccontextmanager
            async def acquire(self, *, timeout):
                yield conn

        async def send(value):
            assert committed and value == token
            return SimpleNamespace(outcome=outcome)

        conn = Connection()
        send_mock = AsyncMock(side_effect=send)
        pool = Pool()
        assert await run_news_cycle(pool, sender=send_mock) is None
        conn.fetchrow.assert_not_awaited()
        if not commit_ok:
            with pytest.raises(RuntimeError, match="commit unknown"):
                await run_news_cycle(pool,sender=send_mock,enabled=True)
            send_mock.assert_not_awaited()
            conn.fetchval.assert_not_awaited()
            return
        assert await run_news_cycle(pool,sender=send_mock,enabled=True) == wanted
        send_mock.assert_awaited_once()
        conn.fetchval.assert_awaited_once_with(
            "SELECT wokker_push_runtime.finish_news($1,$2,$3,$4)",11,21,3,wanted,timeout=3,
        )
    asyncio.run(verify())


def test_production_news_startup_keeps_scope_and_credential_boundary(monkeypatch):
    async def verify():
        flags = dict(dict.fromkeys(_GATES,"1"),
                     WOKKER_NOTIFICATION_OUTBOX_NEWS="1",
                     WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS="1",
                     WOKKER_WORK_PUSH_STAFF_DELIVERY="1",
                     WOKKER_WORK_NOTIFICATION_DATABASE_NAME="fixture",
                     WOKKER_WORK_NOTIFICATION_DATABASE_URL="synthetic",
                     WOKKER_WORK_NOTIFICATION_SENDER_EMAIL="synthetic")
        pool = SimpleNamespace(close=AsyncMock())
        opener = AsyncMock(return_value=pool)
        admit = AsyncMock(return_value=True)
        dispatch = AsyncMock()
        monkeypatch.setattr("utils.wokker_notification_startup.admit_news_runtime",admit)
        monkeypatch.setattr("utils.wokker_notification_startup.run_news_cycle",dispatch)

        def factory(**kwargs):
            async def ctx(_):
                assert await kwargs["admission"](("news",))
                await kwargs["dispatch"](pool,sender=None,enabled=True)
                flags["WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS"] = "0"
                assert not await kwargs["admission"](("news",))
                await kwargs["dispatch"](pool,sender=None,enabled=True)
                yield
            return ctx

        async def run():
            application = web.Application()
            application.cleanup_ctx.append(notification_startup(
                env=flags,open_pool=opener,context_factory=factory,
            ))
            runner = web.AppRunner(application)
            await runner.setup()
            await runner.cleanup()

        flags["WOKKER_NOTIFICATION_OUTBOX_ORDERS"] = "1"
        await run()
        opener.assert_not_awaited()
        del flags["WOKKER_NOTIFICATION_OUTBOX_ORDERS"]
        await run()
        opener.assert_awaited_once_with("synthetic")
        admit.assert_awaited_once_with(pool,("news",),"fixture")
        dispatch.assert_awaited_once_with(pool,sender=None,enabled=True)
        pool.close.assert_awaited_once()
    asyncio.run(verify())


def test_postgres_news_runtime_role_not_table_access():
    import os
    from pathlib import Path
    from uuid import uuid4

    import asyncpg

    dsn = os.getenv("WOKKER_WORK_CI_DSN")
    if dsn != "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci":
        pytest.skip("requires dedicated disposable PostgreSQL")
    database = "wk_news_" + uuid4().hex
    roles = ("wokker_push_news_sender","wokker_push_news_definer")
    installer = "wk_install_" + uuid4().hex
    password = "synthetic-only-not-production"
    token_value = "synthetic_fixture_token_abcdefghijklmn"

    async def verify():
        from utils.wokker_notification_news_runtime import admit_news_runtime
        admin = await asyncpg.connect(dsn)
        db = None
        pool = None
        created = []
        made_database = False
        try:
            await admin.execute(f"CREATE DATABASE {database}")
            made_database = True
            for role in roles:
                await admin.execute(f"CREATE ROLE {role} " +
                                    (f"LOGIN PASSWORD '{password}'" if role==roles[0] else "NOLOGIN"))
                created.append(role)
            await admin.execute(f"CREATE ROLE {installer} NOLOGIN NOSUPERUSER")
            created.append(installer)
            await admin.execute(f"GRANT {roles[1]} TO {installer}")
            await admin.execute(f"ALTER DATABASE {database} OWNER TO {installer}")
            db = await asyncpg.connect(dsn.rsplit("/",1)[0]+"/"+database)
            await db.execute("""
                REVOKE CREATE ON SCHEMA public FROM PUBLIC;
            """)
            await db.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {installer}")
            await db.execute(f"SET ROLE {installer}")
            await db.execute("""
                CREATE TABLE users(user_id bigint PRIMARY KEY, login text, position text,is_fired bool);
                CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                CREATE TABLE wokker_native_push_devices(session_key text,token_digest text,
                    provider_token text,installed integer,work_consent boolean,expires_at timestamptz);
                CREATE TABLE news(id bigint PRIMARY KEY,status text,restaurant_key text);
            """)
            for name in ("outbox-draft","delivery-draft","supervisor-draft"):
                await db.execute(Path(f"docs/sql/wokker-notification-{name}.sql").read_text())
            await db.execute(Path("docs/sql/wokker-push-news-runtime.sql").read_text())
            assert await db.fetchval(
                "SELECT NOT has_schema_privilege($1, 'wokker_push_runtime', 'CREATE')",
                roles[1],
            )
            await db.execute("RESET ROLE")
            pool = await asyncpg.create_pool(host="127.0.0.1",port=5432,database=database,
                                             user=roles[0],password=password,min_size=1,max_size=2)
            assert await admit_news_runtime(pool,("news",),database)
            assert not await admit_news_runtime(pool,("orders",),database)
            async with pool.acquire() as worker:
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await worker.fetch("SELECT provider_token FROM public.wokker_native_push_devices")
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await worker.execute("UPDATE public.wokker_notification_deliveries SET state='ready'")
                assert await worker.fetchrow("SELECT * FROM wokker_push_runtime.take_news()") is None
            await db.execute("""
                INSERT INTO news VALUES (1,'published',NULL),(2,'published','other'),(3,'draft',NULL),
                    (4,'published',NULL);
                INSERT INTO wokker_notification_outbox(kind,occurrence,restaurant_key,created_at)
                VALUES ('news.published','news:1',NULL,clock_timestamp()-interval '1 hour'),
                    ('news.published','news:2','other',clock_timestamp()),
                    ('news.published','news:3',NULL,clock_timestamp()),
                    ('news.published','news:4',NULL,clock_timestamp());
                INSERT INTO wokker_push_runtime.news_settings VALUES (true,clock_timestamp()-interval '1 minute');
                INSERT INTO users VALUES (21,'worker','Сотрудник',false),(22,'guest','Тайный гость',false),
                    (23,'old','Сотрудник',false),(24,'optout','Сотрудник',false);
                INSERT INTO web_sessions VALUES ('worker_login',21,now()),('guest_login',22,now()),
                    ('old_login',23,now()-interval '31 days'),('optout_login',24,now());
            """)
            for idx, key in enumerate(("worker_login","guest_login","old_login","optout_login")):
                await db.execute("""INSERT INTO wokker_native_push_devices
                    VALUES($1,$2,$3,12,$4,now()+interval '1 hour')""",key,str(idx)*64,token_value,idx!=3)
            seen = []
            async def sink(received):
                assert received == token_value
                assert await db.fetchval("""SELECT state FROM wokker_notification_deliveries
                                            WHERE user_id=21""") == "sending"
                seen.append(received)
                return SimpleNamespace(outcome=ProviderOutcome.ACCEPTED)
            checks = await asyncio.gather(*[run_news_cycle(pool,sender=sink,enabled=True) for _ in range(2)])
            assert set(checks) == {"accepted",None}
            assert len(seen)==1
            assert await run_news_cycle(pool,sender=sink,enabled=True) is None
            rows = await db.fetch("""SELECT d.user_id,d.state,o.occurrence FROM wokker_notification_deliveries d
                                       JOIN wokker_notification_outbox o ON o.id=d.outbox_id""")
            assert [tuple(row) for row in rows] == [(21,"accepted","news:4")]
            await db.execute("""
                INSERT INTO news VALUES (5,'published',NULL),(6,'published',NULL);
                INSERT INTO wokker_notification_outbox(kind,occurrence)
                    VALUES ('news.published','news:5'),('news.published','news:6');
                INSERT INTO web_sessions VALUES ('worker_second',21,now());
            """)
            await db.execute("""INSERT INTO wokker_native_push_devices
                VALUES('worker_second',$1,$2,12,true,now()+interval '1 hour')""", "e"*64,token_value)
            assert await run_news_cycle(pool,sender=sink,enabled=True) is None
            await db.execute("DELETE FROM wokker_native_push_devices WHERE session_key='worker_second'")
            async with pool.acquire() as worker:
                attempt = await worker.fetchrow("SELECT * FROM wokker_push_runtime.take_news()")
                assert attempt["user_id"]==21 and attempt["generation"]==1
            await db.execute("""UPDATE wokker_notification_deliveries SET lease_until=now()-interval '1 second'
                                WHERE outbox_id=$1 AND user_id=21 AND state='sending'""",attempt["outbox_id"])
            async with pool.acquire() as worker:
                later = await worker.fetchrow("SELECT * FROM wokker_push_runtime.take_news()")
                assert later["outbox_id"] != attempt["outbox_id"]
                assert await worker.fetchval(
                    "SELECT wokker_push_runtime.finish_news($1,$2,$3,'accepted')",
                    attempt["outbox_id"],21,1,
                ) is None
            assert await db.fetchval("""SELECT state FROM wokker_notification_deliveries
                                        WHERE outbox_id=$1 AND user_id=21""",attempt["outbox_id"])=="uncertain"

            # Both explicit kitchen titles and the canonical HR alias receive only
            # new global news; arbitrary titles, auditors and opt-outs still do not.
            await db.execute("""
                UPDATE news SET status='draft' WHERE id IN (4,5,6);
                INSERT INTO news VALUES (7,'published',NULL);
                INSERT INTO wokker_notification_outbox(kind,occurrence)
                    VALUES ('news.published','news:7');
                INSERT INTO users VALUES
                    (25,'hr_alias','HR специалист',false),
                    (26,'cold','Повар холодного цеха',false),
                    (27,'hot','Повар горячего цеха',false),
                    (28,'auditor','Аудитор',false),
                    (29,'unknown','Неизвестная должность',false),
                    (30,'fired','Повар горячего цеха',true),
                    (31,'no_consent','HR специалист',false);
            """)
            for uid in range(25,32):
                await db.execute("INSERT INTO web_sessions VALUES ($1,$2,now())", f"alias_{uid}",uid)
                await db.execute("""INSERT INTO wokker_native_push_devices
                    VALUES($1,$2,$3,12,$4,now()+interval '1 hour')""",
                    f"alias_{uid}",f"{uid:064x}",f"{token_value}{uid}",uid!=31)
            received_tokens = []

            async def accepted(token):
                received_tokens.append(token)
                return SimpleNamespace(outcome=ProviderOutcome.ACCEPTED)

            for _ in range(4):
                assert await run_news_cycle(pool,sender=accepted,enabled=True) == "accepted"
            assert await run_news_cycle(pool,sender=accepted,enabled=True) is None
            assert received_tokens == [token_value]+[f"{token_value}{uid}" for uid in (25,26,27)]
            assert [tuple(row) for row in await db.fetch("""
                SELECT d.user_id,d.state FROM wokker_notification_deliveries d
                JOIN wokker_notification_outbox o ON o.id=d.outbox_id
                WHERE o.occurrence='news:7' ORDER BY d.user_id
            """)] == [(uid,"accepted") for uid in (21,25,26,27)]

        finally:
            if pool:
                await pool.close()
            if db:
                await db.close()
            if made_database:
                await admin.execute(f"DROP DATABASE {database}")
            for role in created:
                await admin.execute(f"DROP ROLE {role}")
            await admin.close()
    asyncio.run(verify())
