import asyncio
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from dataclasses import replace
import pytest

from deploy.sales_history_pilot_off.export_review import Proof, Projection, export_fixture
from deploy.sales_history_pilot_off.auth_review import Approval, make_fixture_handler

DAY = date(2001,1,1)
REV = "a"*64
PROOF = Proof("own",DAY,REV,Decimal("100.10"),3,False)


class Connection:
    def __init__(self, row=None, identity=True):
        self.row = row or dict(turnover=Decimal("100.10"),row_count=3,amount_count=3)
        self.identity = identity
        self.reads = 0

    @asynccontextmanager
    async def transaction(self, **kw):
        assert kw == {"readonly":True,"isolation":"repeatable_read"}
        yield

    async def fetchval(self, query):
        assert "sales_history_export_fixture" in query
        return self.identity

    async def fetchrow(self, sql, key, day):
        assert key == "own" and day == DAY
        assert "SUM(total_amount)" in sql
        self.reads += 1
        return self.row


def test_export_exact_projection():
    actual = asyncio.run(export_fixture(Connection(),PROOF))
    assert actual == Projection("own",DAY,REV,Decimal("100.10"),True)


@pytest.mark.parametrize("row,identity", [
    ({"turnover":Decimal("100.11"),"row_count":3,"amount_count":3},True),
    ({"turnover":Decimal("100.10"),"row_count":4,"amount_count":4},True),
    ({"turnover":Decimal("100.10"),"row_count":3,"amount_count":2},True),
    ({"turnover":Decimal("100.10"),"row_count":3,"amount_count":3},False),
])
def test_export_refuses_wrong_parity_or_identity(row,identity):
    conn = Connection(row,identity)
    with pytest.raises(RuntimeError):
        asyncio.run(export_fixture(conn,PROOF))
    if not identity:
        assert conn.reads == 0


def test_empty_requires_independent_evidence():
    conn = Connection(dict(turnover=Decimal("0"),row_count=0,amount_count=0))
    with pytest.raises(ValueError):
        asyncio.run(export_fixture(conn,replace(PROOF,row_count=0,turnover=Decimal("0"))))
    assert conn.reads == 0
    assert asyncio.run(export_fixture(conn,replace(PROOF,row_count=0,turnover=Decimal("0"),explicitly_empty=True))).turnover == 0


def test_actual_session_and_directory_with_separate_fake_pools(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import portal_session, sales
    cookie = "x"*43
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET","ab"*32)
    key = portal_session._session_db_key(cookie,portal_session._portal_secret())
    user = dict(user_id=99,position="Owner",is_super_admin=True,is_admin=True,
                login="synthetic",is_fired=False)
    initial = user.copy()
    alive = True
    down = False
    revoke_while_reading = False
    wrong_revision = False
    scopes = [{"key":"own","name":"Own"},{"key":"foreign","name":"Foreign"},{"key":"office","name":"Офис"}]
    reads = []

    async def session_run(fn,*args):
        if fn is portal_session._sync_get_session_user:
            return 99 if alive and args == (key,) else None
        if fn is portal_session._sync_get_user:
            assert args == (99,)
            return user.copy()
        raise AssertionError("unexpected auth operation")

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield self

        async def fetch(self, query,*args):
            assert "FROM restaurants r" in query and "force_status" in query
            return list(scopes)

    async def separate_reader(key, day, revision):
        nonlocal alive
        reads.append((key,day,revision))
        assert (key,day,revision) == ("own",DAY,REV)
        if down:
            raise OSError()
        if revoke_while_reading:
            alive = False
        return Projection(key,day,"b"*64 if wrong_revision else revision,Decimal("100.10"),True)

    monkeypatch.setattr(portal_session,"_run",session_run)
    monkeypatch.setattr(sales.db,"get_pool",lambda app:Pool())
    app = web.Application()
    app.router.add_post("/fixture",make_fixture_handler(Approval(99,"own",DAY,REV),separate_reader))
    headers = {"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,
               "Cookie":f"{portal_session.PORTAL_COOKIE_NAME}={cookie}"}
    body = dict(channel="all", period="custom", restaurant_key="own",
                date_from=DAY.isoformat(),date_to=DAY.isoformat())

    async def exercise():
        nonlocal alive,down,revoke_while_reading,wrong_revision
        async with TestClient(TestServer(app)) as c:
            async def post(status,h=headers,b=body):
                resp=await c.post("/fixture",headers=h,json=b)
                assert resp.status == status
                assert resp.headers["Cache-Control"] == "no-store"
                return await resp.json()
            assert (await post(200))["turnover"] == "100.10"
            count=len(reads)
            for h in (headers|{"Authorization":"Bearer fixture"},headers|{"Origin":"https://other.invalid"},
                      headers|{"Host":"other.invalid"},headers|{"Cookie":""},
                      headers|{"Cookie":headers["Cookie"]+"; "+headers["Cookie"]}):
                await post(401,h)
            await post(403,b=body|{"restaurant_key":"foreign"})
            await post(403,b=body|{"date_to":"2001-01-02"})
            user.update(is_super_admin=False,position="Территориальный управляющий",
                        permissions={"sales_access":True})
            await post(403)
            user.clear()
            user.update(initial)
            scopes.pop(0)
            await post(403)
            scopes.insert(0,{"key":"own","name":"Own"})
            assert len(reads)==count
            down=True
            await post(503)
            down=False
            wrong_revision=True
            await post(503)
            wrong_revision=False
            revoke_while_reading=True
            await post(401)
            count=len(reads)
            await post(401)
            assert len(reads)==count
    asyncio.run(exercise())
