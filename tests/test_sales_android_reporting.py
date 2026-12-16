import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_sales


def test_android_reuses_report_contract_and_preserves_auth_boundaries(monkeypatch, tmp_path):
    native = {"user_id": 11, "position": "Территориальный управляющий"}
    portal = {"user_id": 12, "position": "Территориальный управляющий"}
    used = []

    async def identify_native(request):
        return native if request.headers.get("Authorization") == "Bearer android-fixture" else None

    async def identify_portal(request):
        return portal if request.cookies.get("test_portal") == "signed" else None

    async def scope(request, conn=None, *, user, active_only=False, portal_read=False):
        assert active_only and portal_read
        used.append(user["user_id"])
        return ["allowed"]

    async def dashboard(request, body, *, portal_user):
        assert body["mobile_summary"] is True
        used.append(portal_user["user_id"])
        if body.get("restaurant_keys") != ["allowed"]:
            return web.json_response({"error": "scope"}, status=403)
        return web.json_response({"channels": [{"key":"hall","checks":3}], "metrics": {"checks":3}})

    async def rating(request, allowed):
        assert allowed == ["allowed"]
        return web.json_response({"configured":True})

    async def restaurants(request, user):
        keys = await portal_sales._sales_restaurant_scope(request, user=user, active_only=True, portal_read=True)
        return web.json_response({"restaurants":[{"key":k} for k in keys]})

    monkeypatch.setattr(portal_sales, "_sales_user", identify_native)
    monkeypatch.setattr(portal_sales, "get_portal_session_user", identify_portal)
    monkeypatch.setattr(portal_sales, "sales_allowed", lambda user: user is portal)
    monkeypatch.setattr(portal_sales, "_sales_restaurant_scope", scope)
    monkeypatch.setattr(portal_sales, "_mobile_restaurants", restaurants)
    monkeypatch.setattr(portal_sales, "sales_dashboard_data", dashboard)
    monkeypatch.setattr(portal_sales, "board", rating)

    async def run():
        app=web.Application()
        portal_sales.register_sales(app, tmp_path)
        headers={"Authorization":"Bearer android-fixture"}
        body={"period":"yesterday","mobile_summary":True,"restaurant_keys":["allowed"]}
        async with TestClient(TestServer(app)) as client:
            response=await client.post(portal_sales.ANDROID_API+"/overview",json=body,headers=headers)
            assert response.status==200 and response.headers["Cache-Control"]=="no-store"
            assert (await response.json())["metrics"]["checks"]==3
            # A native bearer does not authorize an iPhone portal call, nor vice versa.
            assert (await client.post(portal_sales.API+"/overview",json=body,headers=headers)).status==401
            assert (await client.post(portal_sales.ANDROID_API+"/overview",json=body,cookies={"test_portal":"signed"})).status==401
            assert (await client.post(portal_sales.API+"/overview",json=body,cookies={"test_portal":"signed"})).status==200
            assert (await client.post(portal_sales.ANDROID_API+"/overview",json={**body,"restaurant_keys":["other"]},headers=headers)).status==403
            assert (await client.post(portal_sales.ANDROID_API+"/plans",json={"action":"apply"},headers=headers)).status==400
            assert (await client.post(portal_sales.ANDROID_API+"/overview",json={**body,"mobile_refresh":True},headers=headers)).status==400
            assert (await client.post(portal_sales.ANDROID_API+"/rating",json={},headers=headers)).status==200
            response=await client.get(portal_sales.ANDROID_API+"/restaurants",headers=headers)
            assert (await response.json())["restaurants"]==[{"key":"allowed"}]
            assert (await client.post(portal_sales.ANDROID_API+"/logout",json={},headers=headers)).status==404
        assert used==[11,12,11,11,11]

    asyncio.run(run())
