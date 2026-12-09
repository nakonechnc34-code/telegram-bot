import asyncio
from contextlib import contextmanager
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg2
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_access as p
from routes.portal_session import PORTAL_ORIGIN
from utils.portal_policy import Role


def test_catalog_is_editable_only_within_the_role_ceiling():
    assert p.clean_grants({"orders.open":"own_restaurant","orders.submit":None},Role.MANAGER)=={
        "orders.open":"own_restaurant"}
    assert p.clean_grants({"orders.submit":"none"},Role.HR)=={"orders.submit":"none"}
    for val in ({"orders.submit":"network"},{"admin.rights":"none"},{"control.guest.open":"assigned_tasks"},
                {"time.approve":"own_restaurant"},{"orders.submit":"self"}):
        with pytest.raises(ValueError):
            p.clean_grants(val,Role.MANAGER)
    assert p.role_for(" HR‑специалист ")==Role.HR
    assert p.role_for("Специалист офиса")==Role.OTHER
    assert p.role_for("Управляющий")==Role.OTHER
    assert p.role_for("Территориальный управляющий")==Role.TERRITORY
    assert p.role_for("Управляющий сменой")==Role.MANAGER


@pytest.mark.skipif(not os.environ.get("PORTAL_TEST_DSN"),reason="isolated PostgreSQL required")
def test_owner_can_set_position_and_person_overrides_without_changing_original_roles():
    dsn=os.environ["PORTAL_TEST_DSN"]
    schema="portal_"+uuid4().hex
    source=Path(__file__).resolve().parents[1]
    admin=psycopg2.connect(dsn)
    admin.autocommit=True
    with admin.cursor() as c:
        c.execute(f"CREATE SCHEMA {schema}")

    @contextmanager
    def connect():
        conn=psycopg2.connect(dsn,options=f"-c search_path={schema}")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    async def scenario():
        with connect() as db,db.cursor() as c:
            c.execute((source/"database/000_create_core_tables.sql").read_text())
            for _ in range(2):
                c.execute((source/"database/056_portal_grants.sql").read_text())
            c.execute("""INSERT INTO positions (id,name) VALUES
                (10,'Управляющий сменой'),(11,'Тайный гость');
                INSERT INTO users (user_id,full_name,position,is_super_admin)
                 VALUES (1,'Владелец','Администратор',TRUE),(2,'Тест УС','Управляющий сменой',FALSE),
                        (3,'Тест гость','Тайный гость',FALSE);""")
        app=web.Application()
        app.add_routes(p.routes)
        async def caller(req):
            return {"user_id":1,"is_super_admin":req.headers.get("X-Test-Role")=="owner"}
        with patch.object(p,"get_portal_session_user",caller),patch.object(p,"get_conn",connect):
            async with TestClient(TestServer(app)) as client:
                headers={"Host":"wokkeruser.ru","Origin":PORTAL_ORIGIN,"X-Test-Role":"owner"}
                async def post(action,data,status=200,extra=None):
                    async with client.post("/api/portal/access/"+action,json=data,headers={**headers,**(extra or {})}) as r:
                        assert r.status==status
                        return (await r.json()).get("data")
                position={"kind":"position","id":10}
                person={"kind":"person","id":2}
                await post("read",position,403,{"Origin":"https://other.invalid"})
                await post("read",person,403,{"X-Test-Role":"manager"})
                await post("read",{"kind":"person","id":3},403)
                await post("save",{**position,"revision":0,"permissions":{"orders.submit":"network"}},400)
                assert (await post("read",position))["effective"]["orders.submit"]=="own_restaurant"
                r=await post("save",{**position,"revision":0,"permissions":{"orders.submit":"none"}})
                assert r["revision"]==1 and r["effective"]["orders.submit"]=="none"
                assert (await post("read",person))["effective"]["orders.submit"]=="none"
                await post("save",{**position,"revision":0,"permissions":{}},409)
                r=await post("save",{**person,"revision":0,"permissions":{"orders.submit":"own_restaurant"}})
                assert r["effective"]["orders.submit"]=="own_restaurant"
                r=await post("save",{**person,"revision":1,"permissions":{"orders.submit":None}})
                assert r["effective"]["orders.submit"]=="none"
        with connect() as db, db.cursor() as c:
            c.execute("SELECT COUNT(*) FROM portal_grants_history")
            assert c.fetchone()[0]==3
            c.execute("SELECT is_admin,position,permissions FROM users WHERE user_id=2")
            assert c.fetchone()==(False,"Управляющий сменой",{})
    try:
        asyncio.run(scenario())
    finally:
        with admin.cursor() as c:
            c.execute(f"DROP SCHEMA {schema} CASCADE")
        admin.close()
