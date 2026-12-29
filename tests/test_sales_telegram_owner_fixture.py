"""Test-only owner fence around the real Sales schedule tick. No provider calls."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime,timedelta
import os
from pathlib import Path
import threading
from unittest.mock import AsyncMock,Mock
from uuid import uuid4

import asyncpg
import pytest
from utils import sales_telegram_schedule as schedule

MARKER="WOKKER_SALES_OWNER_FIXTURE"
DSN="postgresql://fixture_admin:fixture_only@127.0.0.1:5432/sales_test"


class OwnerDenied(RuntimeError):
    pass


class Lease:
    def __init__(self,conn,lock,expected):
        self.conn,self.lock,self.expected=conn,lock,expected

    async def check(self):
        if self.conn.is_closed():
            raise OwnerDenied("fixture_session_lost")
        try:
            live=await self.conn.fetchval("""SELECT EXISTS(SELECT FROM pg_locks
              WHERE locktype='advisory' AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
                AND classid=$1::oid AND objid=$2::oid AND objsubid=2 AND pid=pg_backend_pid() AND granted)""",*self.lock)
            row=await self.conn.fetchrow("SELECT mode,epoch,owner FROM worker_control WHERE singleton")
            if not live or row is None or tuple(row)!=self.expected:
                raise OwnerDenied("fixture_owner_changed")
        except OwnerDenied:
            raise
        except Exception:
            raise OwnerDenied("fixture_witness_failed") from None


class FencedPool:
    """Fixture adapter: check before each actual tick DB acquisition."""
    def __init__(self,pool,lease):
        self.pool,self.lease=pool,lease

    @asynccontextmanager
    async def acquire(self):
        await self.lease.check()
        async with self.pool.acquire() as conn:
            yield conn


class Fixture:
    def __init__(self,schema,lock,pool,admin):
        self.schema,self.lock,self.pool,self.admin=schema,lock,pool,admin

    async def connection(self):
        return await asyncpg.connect(DSN,server_settings={"search_path":self.schema})

    @asynccontextmanager
    async def lease(self,expected):
        conn=await self.connection()
        acquired=False
        try:
            acquired=await conn.fetchval("SELECT pg_try_advisory_lock($1::int,$2::int)",*self.lock)
            if not acquired:
                raise OwnerDenied("fixture_busy")
            lease=Lease(conn,self.lock,expected)
            await lease.check()
            yield lease
        finally:
            if not conn.is_closed():
                if acquired:
                    await conn.fetchval("SELECT pg_advisory_unlock($1::int,$2::int)",*self.lock)
                await conn.close()

    async def switch(self,old,new):
        # Synthetic operator uses same exclusive lock and exact old epoch.
        async with self.lease(old) as lease:
            async with lease.conn.transaction():
                result=await lease.conn.fetchval("""UPDATE worker_control
                    SET mode=$4,epoch=$5,owner=$6
                    WHERE singleton AND mode=$1 AND epoch=$2 AND owner=$3 RETURNING TRUE""",*old,*new)
                if not result:raise OwnerDenied("fixture_transition_refused")

    async def run(self,expected,now,on_lease=None):
        # Test-only drain: don't cancel to_thread provider call while releasing
        # ownership. Bounded production timeout/stop-grace still needs proof.
        if expected[0] not in ("inline","external"):
            raise OwnerDenied("fixture_off")
        async with self.lease(expected) as lease:
            if on_lease:on_lease(lease)
            task=asyncio.create_task(schedule.tick(FencedPool(self.pool,lease),now,{}))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise

    async def wait_released(self):
        # A terminated client socket is not itself proof the PG backend has
        # released the session lock. Observe the actual lock before handover.
        for _ in range(100):
            busy=await self.admin.fetchval("""SELECT EXISTS(SELECT FROM pg_locks
                WHERE locktype='advisory' AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
                AND classid=$1::oid AND objid=$2::oid AND objsubid=2 AND granted)""",*self.lock)
            if not busy:return
            await asyncio.sleep(.02)
        raise AssertionError("fixture lease not released")

    async def claims(self):
        return [tuple(x) for x in await self.admin.fetch(
            "SELECT scheduled_at,state FROM sales_telegram_dispatches ORDER BY scheduled_at")]


@asynccontextmanager
async def fixture():
    if os.getenv(MARKER)!="1":pytest.skip("disposable PostgreSQL only")
    if os.getenv("SALES_OWNER_TEST_DSN")!=DSN or os.getenv("DATABASE_URL")!=DSN or os.getenv("BOT_TOKEN"):
        pytest.fail("unexpected fixture target")
    name="sales_owner_"+uuid4().hex
    lock=(int(uuid4().hex[:7],16),int(uuid4().hex[:7],16))
    admin=await asyncpg.connect(DSN)
    pool=None
    current=("inline",uuid4(),"fixture-core")
    other=("external",uuid4(),"fixture-reader")
    now=datetime(2026,12,29,14,10,tzinfo=schedule.CLOCK)
    try:
        assert tuple(await admin.fetchrow("SELECT current_database(),current_user::text"))==("sales_test","fixture_admin")
        await admin.execute(f'CREATE SCHEMA "{name}"; SET search_path TO "{name}"')
        await admin.execute("CREATE TABLE users(user_id bigint PRIMARY KEY); INSERT INTO users VALUES (1)")
        ddl=(Path(__file__).resolve().parents[1]/"database/048_sales_telegram_schedule.sql").read_text()
        await admin.execute(ddl);await admin.execute(ddl)
        await admin.execute("""CREATE TABLE worker_control(singleton boolean PRIMARY KEY CHECK(singleton),
            mode text NOT NULL CHECK(mode IN ('inline','external','off')),epoch uuid NOT NULL,owner text NOT NULL)""")
        await admin.execute("INSERT INTO worker_control VALUES(true,$1,$2,$3)",*current)
        await admin.execute("""INSERT INTO sales_telegram_schedules
            (territory_id,chat_id,topic_id,chat_title,topic_link,slots,enabled,revision,test_state,enabled_at,changed_by)
            VALUES(1,-10012345,3,'synthetic','synthetic',ARRAY['14:00','16:00','18:00'],true,$1,'sent',$2,1)""",
            uuid4(),now-timedelta(hours=1))
        pool=await asyncpg.create_pool(DSN,server_settings={"search_path":name},min_size=1,max_size=2)
        yield Fixture(name,lock,pool,admin),current,other,now
    finally:
        if pool:await pool.close()
        await admin.execute("RESET search_path")
        await admin.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
        await admin.close()


def mocks(monkeypatch,verify,send):
    monkeypatch.setattr(schedule,"report",AsyncMock(return_value="synthetic fixture only"))
    monkeypatch.setattr(schedule,"api",lambda:object())
    monkeypatch.setattr(schedule,"verify_group",verify)
    monkeypatch.setattr(schedule,"send",send)
    monkeypatch.setattr(schedule,"Telegram",Mock(side_effect=AssertionError("real provider forbidden")))


async def wait_thread(event):
    assert await asyncio.to_thread(event.wait,5),"mock thread not reached"


def test_owner_exclusion_transition_and_durable_no_replay(monkeypatch):
    async def scenario():
        async with fixture() as (f,inline,external,now):
            entered=threading.Event();release=threading.Event()
            def blocked_verify(*args):
                entered.set()
                if not release.wait(5):raise TimeoutError("fixture blocked")
            verify=Mock(side_effect=blocked_verify)
            publish=Mock(side_effect=[123,TimeoutError("fixture unknown"),124])
            mocks(monkeypatch,verify,publish)
            first=asyncio.create_task(f.run(inline,now))
            try:
                await wait_thread(entered)
                with pytest.raises(OwnerDenied):await f.run(inline,now)
                with pytest.raises(OwnerDenied):await f.run(external,now)
                with pytest.raises(OwnerDenied):await f.switch(inline,external)
                assert verify.call_count==1 and publish.call_count==0
            finally:
                release.set();await first
            assert publish.call_count==1
            await f.switch(inline,external)
            with pytest.raises(OwnerDenied):await f.run(inline,now)
            # Same durable slot is consumed even after a new owner/epoch.
            await f.run(external,now)
            assert verify.call_count==1 and publish.call_count==1
            await f.run(external,now+timedelta(hours=2))
            await f.run(external,now+timedelta(hours=2,minutes=1))
            assert publish.call_count==2
            assert [x[1] for x in await f.claims()]==["sent","unconfirmed"]
            await f.run(external,now+timedelta(hours=4))
            assert publish.call_count==3
            assert [x[1] for x in await f.claims()]==["sent","unconfirmed","sent"]
            off=("off",uuid4(),"fixture-stopped")
            await f.switch(external,off)
            with pytest.raises(OwnerDenied):await f.run(external,now)
            with pytest.raises(OwnerDenied):await f.run(off,now)
            assert publish.call_count==3
    asyncio.run(scenario())


def test_graceful_drain_retains_owner_during_actual_to_thread_send(monkeypatch):
    async def scenario():
        async with fixture() as (f,inline,external,now):
            entered=threading.Event();release=threading.Event()
            def blocked_send(*args):
                entered.set()
                if not release.wait(5):raise TimeoutError("fixture blocked")
                return 123
            verify=Mock();publish=Mock(side_effect=blocked_send)
            mocks(monkeypatch,verify,publish)
            task=asyncio.create_task(f.run(inline,now))
            try:
                await wait_thread(entered)
                assert [x[1] for x in await f.claims()]==["attempted"]
                task.cancel()
                await asyncio.sleep(.05)
                assert not task.done()
                with pytest.raises(OwnerDenied):await f.switch(inline,external)
                with pytest.raises(OwnerDenied):await f.run(external,now)
                assert publish.call_count==1
            finally:
                release.set()
                with pytest.raises(asyncio.CancelledError):await task
            assert [x[1] for x in await f.claims()]==["sent"]
            await f.switch(inline,external);await f.run(external,now)
            assert publish.call_count==1
    asyncio.run(scenario())


def test_owner_connection_loss_before_claim_blocks_old_preflight(monkeypatch):
    async def scenario():
        async with fixture() as (f,inline,external,now):
            entered=threading.Event();release=threading.Event();holder=[]
            def blocked_verify(*args):
                entered.set()
                if not release.wait(5):raise TimeoutError("fixture blocked")
            verify=Mock(side_effect=blocked_verify);publish=Mock()
            mocks(monkeypatch,verify,publish)
            task=asyncio.create_task(f.run(inline,now,holder.append))
            try:
                await wait_thread(entered)
                holder[0].conn.terminate()
            finally:
                release.set()
                with pytest.raises(OwnerDenied):await task
            assert publish.call_count==0 and await f.claims()==[]
            await f.wait_released()
            await f.switch(inline,external);await f.run(external,now)
            assert publish.call_count==1
            assert [x[1] for x in await f.claims()]==["sent"]
    asyncio.run(scenario())


def test_attempted_slot_survives_dead_owner_without_false_delivery(monkeypatch):
    async def scenario():
        async with fixture() as (f,inline,external,now):
            verify=Mock();publish=Mock()
            mocks(monkeypatch,verify,publish)
            async with f.lease(inline) as lease:
                # Model a process lost after the durable claim; no actual send.
                await f.admin.execute("""INSERT INTO sales_telegram_dispatches
                    (chat_id,topic_id,scheduled_at,territory_id,state)
                    VALUES(-10012345,3,$1,1,'attempted')""",now.replace(minute=0))
                lease.conn.terminate()
            await f.wait_released()
            await f.switch(inline,external)
            await f.run(external,now)
            verify.assert_not_called();publish.assert_not_called()
            assert [x[1] for x in await f.claims()]==["attempted"]
            await f.run(external,now+timedelta(hours=2))
            assert publish.call_count==1
            assert [x[1] for x in await f.claims()]==["attempted","sent"]
    asyncio.run(scenario())
