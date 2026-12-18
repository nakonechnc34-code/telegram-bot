import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from utils.wokker_notification_single_news_draft import run_single_news


def test_single_news_default_off_and_no_send_on_ambiguous_commit():
    class Connection:
        fetchrow = AsyncMock(return_value={"generation": 1, "provider_token": "fixture"})

        @asynccontextmanager
        async def transaction(self):
            yield
            raise TimeoutError("synthetic commit timeout")

    class Pool:
        @asynccontextmanager
        async def acquire(self, **kwargs):
            yield Connection()

    async def verify():
        sender = AsyncMock()
        assert await run_single_news(None, event_id=1, account_id=2, sender=sender) == "disabled"
        with pytest.raises(TimeoutError):
            await run_single_news(Pool(), event_id=1, account_id=2, sender=sender, enabled=True)
        sender.assert_not_awaited()

    asyncio.run(verify())


def test_provider_is_called_after_commit_and_network_error_finishes_uncertain():
    journal = []

    class Connection:
        @asynccontextmanager
        async def transaction(self):
            yield
            journal.append("committed")

        async def fetchrow(self, _query, *args, **kwargs):
            assert args == (1, 2)
            return {"generation": 4, "provider_token": "fixture"}

        async def fetchval(self, _query, *args, **kwargs):
            assert args == (1, 2, 4, "uncertain")
            journal.append("recorded")
            return "uncertain"

    class Pool:
        @asynccontextmanager
        async def acquire(self, **kwargs):
            yield Connection()

    async def sender(token):
        assert token == "fixture" and journal == ["committed"]
        journal.append("provider")
        raise TimeoutError("synthetic transport loss")

    assert asyncio.run(run_single_news(
        Pool(), event_id=1, account_id=2, sender=sender, enabled=True)) == "uncertain"
    assert journal == ["committed", "provider", "recorded"]


def test_single_news_approved_target_and_terminal_state_in_postgres():
    dsn = "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"
    if os.getenv("WOKKER_WORK_CI_DSN") != dsn:
        pytest.skip("requires dedicated disposable PostgreSQL")
    import asyncpg

    async def verify():
        tag = uuid4().hex
        schema, private, role, outsider = (
            "core_" + tag, "permit_" + tag, "sender_" + tag, "outside_" + tag,
        )
        admin, worker, blocked = [await asyncpg.connect(dsn) for _ in range(3)]
        token = "synthetic-fcm-not-a-real-token"
        digest = "a" * 64
        try:
            await admin.execute(f"CREATE ROLE {role} NOLOGIN; CREATE ROLE {outsider} NOLOGIN; CREATE SCHEMA {schema}")
            await admin.execute(f"""
                CREATE TABLE {schema}.news(id serial PRIMARY KEY,status text,restaurant_key text);
                CREATE TABLE {schema}.users(user_id bigint PRIMARY KEY,login text,position text,is_fired boolean);
                CREATE TABLE {schema}.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
                CREATE TABLE {schema}.wokker_native_push_devices(session_key text PRIMARY KEY,
                    token_digest char(64),provider_token text,installed integer,work_consent boolean,
                    expires_at timestamptz);
                CREATE TABLE {schema}.wokker_notification_outbox(id bigint PRIMARY KEY,kind text,occurrence text,
                    restaurant_key text,created_at timestamptz);
                CREATE TABLE {schema}.wokker_notification_deliveries(outbox_id bigint,user_id bigint,state text,
                    generation bigint,attempts smallint,lease_until timestamptz,
                    expires_at timestamptz,eligible_at timestamptz,PRIMARY KEY(outbox_id,user_id));
                INSERT INTO {schema}.news VALUES(1,'published',NULL);
                INSERT INTO {schema}.users VALUES(7,'fixture','Сотрудник',false);
                INSERT INTO {schema}.web_sessions VALUES('synthetic-login-never-returned',7,now());
                INSERT INTO {schema}.wokker_notification_outbox VALUES(11,'news.published','news:1',NULL,now());
                INSERT INTO {schema}.wokker_notification_deliveries VALUES(11,7,'ready',0,0,NULL,
                    now()+interval '20 minutes',now());
            """)
            await admin.execute(f"""INSERT INTO {schema}.wokker_native_push_devices
                VALUES ('synthetic-login-never-returned',$1,$2,12,true,now()+interval '2 hours')""", digest, token)
            sql = Path("docs/sql/wokker-notification-single-news-draft.sql").read_text()
            await admin.execute(sql.replace("public.", schema + ".").replace("wokker_push_private", private))
            await admin.execute(f"""INSERT INTO {private}.single_news_permit
                VALUES(true,11,7,$1,now()+interval '5 minutes',NULL)""", digest)
            await admin.execute(f"""GRANT USAGE ON SCHEMA {private} TO {role},{outsider};
                GRANT EXECUTE ON FUNCTION {private}.admit_single_news(bigint,bigint),
                  {private}.finish_single_news(bigint,bigint,bigint,text) TO {role};""")
            await worker.execute(f"SET ROLE {role}")
            await blocked.execute(f"SET ROLE {outsider}")
            admit = f"SELECT * FROM {private}.admit_single_news($1,$2)"
            finish = f"SELECT {private}.finish_single_news(11,7,1,$1)"
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await blocked.fetch(admit, 11, 7)
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await worker.fetch(f"SELECT token FROM {schema}.web_sessions")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await worker.execute(f"UPDATE {schema}.wokker_notification_deliveries SET state='sending'")
            assert await worker.fetch(admit, 11, 8) == []
            await admin.execute(f"UPDATE {schema}.news SET status='draft'")
            assert await worker.fetch(admit, 11, 7) == []
            await admin.execute(f"UPDATE {schema}.news SET status='published'")
            await admin.execute(f"UPDATE {schema}.users SET position='Тайный гость'")
            assert await worker.fetch(admit, 11, 7) == []
            await admin.execute(f"UPDATE {schema}.users SET position='Сотрудник'")
            await admin.execute(f"UPDATE {schema}.web_sessions SET last_used_at=now()-interval '2 days'")
            assert await worker.fetch(admit, 11, 7) == []
            await admin.execute(f"UPDATE {schema}.web_sessions SET last_used_at=now()")
            await admin.execute(f"UPDATE {schema}.wokker_native_push_devices SET work_consent=false")
            assert await worker.fetch(admit, 11, 7) == []
            await admin.execute(f"UPDATE {schema}.wokker_native_push_devices SET work_consent=true")
            await admin.execute(f"INSERT INTO {schema}.web_sessions VALUES('fixture-second',7,now())")
            await admin.execute(f"""INSERT INTO {schema}.wokker_native_push_devices
                VALUES ('fixture-second',$1,$2,12,true,now()+interval '2 hours')""", "b"*64, token)
            assert await worker.fetch(admit, 11, 7) == []
            await admin.execute(f"DELETE FROM {schema}.wokker_native_push_devices WHERE session_key='fixture-second'")
            tx = worker.transaction()
            await tx.start()
            try:
                assert len(await worker.fetch(admit, 11, 7)) == 1
                with pytest.raises(asyncpg.LockNotAvailableError):
                    async with admin.transaction():
                        await admin.execute("SET LOCAL lock_timeout='100ms'")
                        await admin.execute(f"UPDATE {schema}.news SET status='draft'")
            finally:
                await tx.rollback()
            async with worker.transaction():
                rows = await worker.fetch(admit, 11, 7)
                assert [dict(row) for row in rows] == [{"generation": 1, "provider_token": token}]
            assert await worker.fetch(admit, 11, 7) == []
            assert await worker.fetchval(finish, "ready") is None
            assert await worker.fetchval(finish, "uncertain") == "uncertain"
            assert await worker.fetchval(finish, "accepted") is None
            assert await worker.fetch(admit, 11, 7) == []
            assert await admin.fetchval(f"SELECT state FROM {schema}.wokker_notification_deliveries") == "uncertain"
        finally:
            await worker.close()
            await blocked.close()
            try:
                await admin.execute(f"""DROP SCHEMA IF EXISTS {private} CASCADE;
                    DROP SCHEMA IF EXISTS {schema} CASCADE;
                    DROP ROLE IF EXISTS {role}; DROP ROLE IF EXISTS {outsider};""")
            finally:
                await admin.close()

    asyncio.run(verify())
