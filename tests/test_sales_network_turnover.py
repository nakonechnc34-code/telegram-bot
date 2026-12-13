import asyncio
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_pilot, portal_sales, sales_network_turnover as report, wokker_native
from routes.sales import _sales_allowed
from utils.auth_helpers import can_enter_sales_turnover

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("position, allowed", [
    ("Территориальный управляющий", True),
    ("HR", True),
    ("HR‑специалист", True),
    ("Руководитель проекта", True),
    (" Специалист  по стандартам ", True),
    ("Главный специалист по стандартам", False),
    ("Аудитор", False),
    ("Тайный гость", False),
    ("Управляющий сменой", False),
    ("Повар", False),
])
def test_exact_turnover_read_roles(position, allowed):
    user = {"position": position}
    assert report.network_turnover_allowed(user) is allowed
    assert not report.network_turnover_allowed({**user, "is_fired": True})
    assert not _sales_allowed(user)
    assert not portal_sales.sales_allowed(user)
    assert not can_enter_sales_turnover(user)


def test_separate_native_and_portal_auth_lanes(monkeypatch):
    subject = {"user": {"position": "Специалист по стандартам", "full_name":"Fixture"}}

    async def portal_user(req):
        return subject["user"] if req.headers.get("Fixture") == "portal" else None

    async def native_user(req, secret):
        return subject["user"] if req.headers.get("Fixture") == "native" else None

    async def scoped(req, conn=None, *, user, period, network_turnover):
        assert network_turnover is True
        assert user == subject["user"]
        return ["a","b"]

    class Conn:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        async def fetch(self, query, start, end, restaurants):
            assert restaurants == ["a","b"]
            return [{"key":"a","name":"A","turnover":123,"has_data":True},
                    {"key":"b","name":"B","turnover":0,"has_data":False}]

    class Pool:
        def acquire(self):
            return Conn()

    monkeypatch.setattr(portal_pilot, "primary_enabled", lambda req: True)
    monkeypatch.setattr(portal_sales, "get_portal_session_user", portal_user)
    monkeypatch.setattr(wokker_native, "_secret", lambda req: b"x")
    monkeypatch.setattr(wokker_native, "_native_user", native_user)
    monkeypatch.setattr(report, "_sales_restaurant_scope", scoped)
    monkeypatch.setattr(report.db, "get_pool", lambda app: Pool())

    async def scenario():
        server = web.Application()
        portal_sales.register_sales(server, ROOT / "frontend")
        wokker_native.register_wokker_native(server)
        portal_path = portal_sales.API + "/network-turnover"
        native_path = wokker_native.PREFIX + "/sales/network-turnover"

        async with TestClient(TestServer(server)) as client:
            for path, credential, wrong in [(portal_path,"portal","native"),(native_path,"native","portal")]:
                assert (await client.get(path, headers={"Fixture":wrong})).status == 401
                assert (await client.post(path, headers={"Fixture":credential})).status == 405
                assert (await client.get(path+"?restaurant_key=b",headers={"Fixture":credential})).status == 400
                result = await client.get(path, headers={"Fixture":credential})
                assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
                row = await result.json()
                assert set(row) == {"date_from","date_to","restaurants","has_data","total"}
                assert set(row["restaurants"][0]) == {"key","name","has_data","turnover"}
                assert row["total"] == 123 and row["restaurants"][1]["has_data"] is False
            full = portal_sales.API
            for path, credential in [(full+"/overview","portal"),(full+"/rating","portal"),
                                     (wokker_native.PREFIX+"/sales/overview","native"),
                                     (wokker_native.PREFIX+"/sales/rating","native")]:
                assert (await client.post(path, headers={"Fixture":credential},json={})).status == 403
            assert (await client.get(full+"/restaurants",headers={"Fixture":"portal"})).status == 403
            assert (await client.get(wokker_native.PREFIX+"/sales/restaurants",headers={"Fixture":"native"})).status == 403
            assert (await client.get("/sales/network-turnover",headers={"Fixture":"portal"},allow_redirects=False)).status == 303
            subject["user"]["position"] = "Аудитор"
            assert (await client.get(portal_path,headers={"Fixture":"portal"})).status == 403
            assert (await client.get(native_path,headers={"Fixture":"native"})).status == 403

    asyncio.run(scenario())
