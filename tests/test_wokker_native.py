import asyncio
import time
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import wokker_native as native
from utils.wokker_native_token import issue, session_key

def test_native_session_and_live_scope(monkeypatch):
    state = {"user_id": 41, "full_name": "Тестовый сотрудник", "position": "Повар",
             "is_super_admin": False, "is_fired": False, "password_hash": "fixture",
             "sales_grant": False, "login": "dem01"}
    sessions = {}
    async def immediate(f,*args):
        return f(*args)
    def create(uid,expected_login,expected_hash,secret,old):
        assert uid == state["user_id"] and expected_hash == state["password_hash"]
        assert expected_login == state["login"]
        token = issue(int(time.time()))
        if old is not None:
            sessions.pop(old, None)
        sessions[session_key(token,secret,int(time.time()))] = uid
        return token
    async def sales_reader(request, user):
        return web.json_response({"scope": "fixture-for-" + str(user["user_id"])})
    monkeypatch.setattr(native, "_run", immediate)
    monkeypatch.setattr(native, "_sync_get_user_by_login", lambda login: state if login=="dem01" else None)
    monkeypatch.setattr(native, "_sync_get_user", lambda uid: state if uid==41 else None)
    monkeypatch.setattr(native, "_sync_get_session_user", sessions.get)
    monkeypatch.setattr(native, "_sync_delete_session", lambda key:sessions.pop(key,None))
    monkeypatch.setattr(native, "_sync_issue_native", create)
    monkeypatch.setattr(native, "verify_password", lambda password, hashed: password=="TestPwd123" and hashed=="fixture")
    monkeypatch.setattr(native, "_check_rate_limit", lambda _: True)
    monkeypatch.setattr(native, "_reset_rate_limit", lambda _: None)
    monkeypatch.setattr(native, "sales_allowed", lambda user: user["sales_grant"])
    monkeypatch.setattr(native, "_mobile_restaurants", sales_reader)
    async def order_reader(request, user):
        assert request.match_info["action"] == "history" and user["user_id"] == 41
        return native._json({"data":{"orders":[]}})
    monkeypatch.setattr(native, "serve_order", order_reader)
    monkeypatch.setattr(native, "read_directory", lambda user: {"items": [{"name": "Проверка каталога"}]})
    monkeypatch.setattr(native, "read_news", lambda user: {"item": None})
    fake_team = {"items": [{"full_name": "Тестовый сотрудник", "position": "Повар", "restaurant_name": "Демо"}], "has_more": False}
    monkeypatch.setattr(native, "read_team", lambda user: fake_team)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET","ab"*32)
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_ENABLED",raising=False)
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_ALL_STAFF",raising=False)
    on_host={"Host":"wokkeruser.ru"}
    path=native.PREFIX
    async def check():
        app=web.Application()
        native.register_wokker_native(app)
        async with TestClient(TestServer(app)) as client:
            response=await client.get(path+"/workspace", headers=on_host)
            assert response.status==404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ENABLED","1")
            monkeypatch.delenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", raising=False)
            assert (await client.get(path+"/workspace", headers=on_host)).status==404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF","1")
            r=await client.post(path+"/login",headers=on_host,json={"login":"dem01","password":"TestPwd123"})
            assert r.status==200
            broad_bearer={**on_host,"Authorization":"Bearer "+(await r.json())["access_token"]}
            assert (await client.get(path+"/sales/restaurants",headers=broad_bearer)).status==403
            assert (await client.post(path+"/logout",headers=broad_bearer)).status==200
            monkeypatch.delenv("WOKKER_NATIVE_ANDROID_ALL_STAFF")
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS","dem01,*")
            assert (await client.get(path+"/workspace", headers=on_host)).status==404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS","dem02")
            assert (await client.post(path+"/login",headers=on_host,json={"login":"dem01","password":"TestPwd123"})).status==401
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS","dem01")
            assert (await client.get(path+"/workspace")).status==404
            assert (await client.get(path+"/workspace",headers={**on_host,"Cookie":"__Host-wokker_portal=m."+"a"*43})).status==401
            assert (await client.post(path+"/login",headers=on_host,json={"login":"dem01","password":"WrongPwd"})).status==401
            r=await client.post(path+"/login",headers=on_host,json={"login":"dem01","password":"TestPwd123"})
            assert r.status==200 and "Set-Cookie" not in r.headers and r.headers["Cache-Control"]=="no-store"
            token=(await r.json())["access_token"]
            bearer={**on_host,"Authorization":"Bearer "+token}
            r=await client.get(path+"/workspace",headers=bearer)
            assert r.status==200
            work = await r.json()
            assert work["modules"]==[] and work["home"]["tiles"]==["standards"]
            assert work["home"]["directory"] is True and work["home"]["news"] is True
            assert (await client.get(path+"/home/restaurants",headers=on_host)).status==401
            result = await client.get(path+"/home/restaurants",headers=bearer)
            assert result.status==200 and result.headers["Cache-Control"]=="no-store"
            assert await result.json()=={"items":[{"name":"Проверка каталога"}]}
            assert (await client.get(path+"/home/news",headers=bearer)).status==200
            state["position"]="Повар холодного цеха"
            cook=await (await client.get(path+"/workspace",headers=bearer)).json()
            assert cook["modules"]==[] and "schedule" in cook["home"]["preview_tiles"]
            assert "schedule" not in cook["home"]["tiles"]
            state["position"]="Управляющий сменой"
            manager=await (await client.get(path+"/workspace",headers=bearer)).json()
            assert manager["modules"]==["orders"]
            assert {"sales","time"} <= set(manager["home"]["preview_tiles"])
            assert "sales" not in manager["home"]["tiles"] and "time" not in manager["home"]["tiles"]
            assert "orders" in manager["home"]["tiles"] and "team" in manager["home"]["tiles"] and "admin" not in manager["home"]["tiles"]
            raw=await client.post(path+"/orders/history",headers=bearer,json={})
            assert raw.status==200 and await raw.json()=={"data":{"orders":[]}}
            assert "Set-Cookie" not in raw.headers
            assert (await client.post(path+"/orders/mark_sent",headers=bearer,json={})).status==404
            assert (await client.post(path+"/orders/history",headers=on_host,json={})).status==401
            state["position"]="Аудитор"
            assert (await client.post(path+"/orders/history",headers=bearer,json={})).status==403
            auditor=(await (await client.get(path+"/workspace",headers=bearer)).json())["home"]
            assert auditor=={"tiles":[],"directory":False,"news":False}
            assert (await client.get(path+"/home/restaurants",headers=bearer)).status==403
            assert (await client.get(path+"/home/news",headers=bearer)).status==403
            state["position"]="Тайный гость"
            assert (await client.get(path+"/workspace",headers=bearer)).status==401
            assert (await client.get(path+"/home/news",headers=bearer)).status==401
            assert (await client.post(path+"/login",headers=on_host,json={"login":"dem01","password":"TestPwd123"})).status==403
            state["position"]="Повар"
            assert (await client.get(path+"/sales/restaurants",headers=bearer)).status==403
            state["sales_grant"]=True
            r=await client.get(path+"/sales/restaurants",headers=bearer)
            assert r.status==200 and await r.json()=={"scope":"fixture-for-41"}
            assert (await client.get(path+"/team",headers=on_host)).status==401
            assert (await client.get(path+"/team",headers=bearer)).status==403
            state["position"]="Территориальный управляющий"
            tu_modules=(await (await client.get(path+"/workspace", headers=bearer)).json())["modules"]
            assert {"orders_owner_read", "team"} <= set(tu_modules) and "orders" not in tu_modules
            assert (await client.get(path+"/team",headers=bearer)).status==200
            assert (await client.post(path+"/orders/submit",headers=bearer,json={})).status==403
            state["position"]="Администратор"
            state["is_super_admin"]=True
            assert "team" in (await (await client.get(path+"/workspace",headers=bearer)).json())["modules"]
            result=await client.get(path+"/team",headers=bearer)
            assert result.status==200 and result.headers["Cache-Control"]=="no-store" and await result.json()==fake_team
            state["is_super_admin"]=False
            assert (await client.get(path+"/team",headers=bearer)).status==403
            state["position"]="Повар"
            assert (await client.get(path+"/admin",headers=bearer)).status==404
            from routes import portal_pilot, wokker_native_control
            monkeypatch.setattr(portal_pilot, "primary_enabled", lambda request: False)
            monkeypatch.setattr(wokker_native_control, "primary_enabled", lambda request: False)
            state.update(position="Администратор", is_admin=True, is_super_admin=True)
            assert "control" not in (await (await client.get(path+"/workspace", headers=bearer)).json())["modules"]
            assert (await client.post(path+"/control/registry",headers=bearer,json={})).status==403
            monkeypatch.setattr(wokker_native_control, "primary_enabled", lambda request: True)
            assert "control" in (await (await client.get(path+"/workspace", headers=bearer)).json())["modules"]
            assert (await client.post(path+"/control/registry",headers=on_host,json={})).status==401
            assert (await client.post(path+"/control/registry",headers=bearer,json={"mode":"pending"})).status==400
            assert (await client.post(path+"/control/write",headers=bearer,json={})).status==404
            state.update(position="Администратор", is_admin=True, is_super_admin=False)
            assert "control" not in (await (await client.get(path+"/workspace", headers=bearer)).json())["modules"]
            assert (await client.post(path+"/control/report",headers=bearer,json={"id":"1"})).status==403
            state.update(position="Повар", is_admin=False, is_super_admin=False)
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS","dem02")
            assert (await client.get(path+"/workspace",headers=bearer)).status==401
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS","dem01")
            state["is_fired"]=True
            assert (await client.get(path+"/workspace",headers=bearer)).status==401
            state["is_fired"]=False
            assert (await client.post(path+"/logout",headers=bearer)).status==200
            assert (await client.get(path+"/workspace",headers=bearer)).status==401
    asyncio.run(check())


def test_native_owner_orders_reuses_only_assigned_portal_queue(monkeypatch):
    from unittest.mock import AsyncMock
    from routes import wokker_native_orders as adapter
    from routes import procurement

    class Conn:
        fetchrow = AsyncMock(return_value={"is_super_admin": True, "is_fired": False})
    owner = {"user_id": 41, "is_super_admin": True, "position": "Администратор"}
    area = [{"key": "fixture"}]
    access = AsyncMock(return_value=(True, area, []))
    row = dict(name="Fixture",date="2026-12-15",status="submitted",received=1,missing_count=2,
               batch="internal", template_name="omit")
    queue = AsyncMock(return_value={"orders":[row],"next_offset":25})
    monkeypatch.setattr(procurement, "access", access)
    monkeypatch.setattr(procurement, "territory_queue", queue)
    async def verify():
        result = await adapter.dispatch_order(Conn(), owner, "owner_queue", {"offset":0})
        assert result == {"orders":[{"name":"Fixture","date":"2026-12-15","status":"submitted",
                                     "received":1,"missing_count":2}],"next_offset":25,"assigned":True}
        assert access.await_args.args[1:] == (41,) and access.await_args.kwargs == {"from_portal":True, "lock":False}
        queue.assert_awaited_once()
        assert queue.await_args.args[1:] == (41, {"status":"all","offset":0}, area)
        import pytest
        for rejected,action,body in (
            (owner, "owner_queue", {"territory_id": 55}),
            ({**owner,"is_super_admin":False},"owner_queue",{}),
            (owner,"submit",{}),
        ):
            with pytest.raises(procurement.OrderError):
                await adapter.dispatch_order(Conn(), rejected, action, body)
        Conn.fetchrow.return_value = {"is_super_admin":False, "is_fired":False}
        with pytest.raises(procurement.OrderError):
            await adapter.dispatch_order(Conn(), owner, "owner_queue", {})
        Conn.fetchrow.return_value = {"is_super_admin":True, "is_fired":False}
        access.return_value = (True, [], [])
        empty = await adapter.dispatch_order(Conn(), owner, "owner_queue", {})
        assert empty == {"orders":[],"next_offset":None,"assigned":False}
        tu = dict(user_id=41, position="Территориальный управляющий", is_super_admin=False)
        for live in (owner, {**tu, "is_fired":True}, {**tu, "position":"Сотрудник"}):
            Conn.fetchrow.return_value = live
            with pytest.raises(procurement.OrderError):
                await adapter.dispatch_order(Conn(), tu, "owner_queue", {})
        assert queue.await_count == 1
    asyncio.run(verify())


def test_native_team_roster_capability_and_request_contract(monkeypatch):
    state = {"user_id": 41, "full_name": "Тестовый руководитель", "position": "Территориальный управляющий",
             "is_super_admin": False, "is_fired": False, "login": "dem01"}
    secret = bytes.fromhex("ba" * 32)
    now = int(time.time())
    token = issue(now)
    key = session_key(token, secret, now)
    calls = []

    async def immediate(f, *args):
        return f(*args)

    async def no_personal(*args, **kwargs):
        return False

    def restaurants(account, session, *, native=False):
        assert session == key and account is state and native
        calls.append("list")
        return [{"key": "alpha", "name": "Альфа"}]

    def week(account, session, restaurant, which, *, native=False):
        assert session == key and account is state and native
        calls.append((restaurant, which))
        return {"restaurant": "Альфа", "today": "2026-12-21", "days": []} if restaurant == "alpha" else None

    monkeypatch.setattr(native, "_run", immediate)
    monkeypatch.setattr(native, "_sync_get_session_user", lambda token: state["user_id"] if token == key else None)
    monkeypatch.setattr(native, "_sync_get_user", lambda _: state)
    monkeypatch.setattr(native.schedule_roster, "native_session_account", lambda token: state if token == key else None)
    monkeypatch.setattr(native.schedule_roster, "restaurants", restaurants)
    monkeypatch.setattr(native.schedule_roster, "week", week)
    monkeypatch.setattr(native.mobile_week, "advertised", no_personal)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ENABLED", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", secret.hex())
    monkeypatch.setenv("WOKKER_SCHEDULE_PUBLICATION_START", "2026-12-20")
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED", raising=False)
    host = {"Host": "wokkeruser.ru"}
    bearer = {**host, "Authorization": "Bearer " + token}

    async def check():
        app = web.Application()
        native.register_wokker_native(app)
        async with TestClient(TestServer(app)) as client:
            path = native.PREFIX + "/team-schedule"
            workspace_url = native.PREFIX + "/workspace"

            async def workspace(allowed):
                async with client.get(workspace_url, headers=bearer) as res:
                    assert res.status == 200
                    result = await res.json()
                    assert ("team_schedule" in result["modules"]) is allowed
                    assert ("team_schedule" in result["home"]["tiles"]) is allowed
                    assert "personal_week" not in result["modules"]
                    assert ("schedule" in result["home"]["tiles"]) == ("schedule" in native.home_access(state)["tiles"])

            await workspace(False)
            assert (await client.post(path, headers=bearer, json={})).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED", "1")
            await workspace(True)
            with monkeypatch.context() as excluded:
                excluded.setattr(native.schedule_roster, "native_session_account", lambda token: None)
                await workspace(False)
                assert (await client.post(path, headers=bearer, json={})).status == 401
            assert (await client.get(path, headers=bearer)).status == 405
            auth_error = await client.post(path, headers=host, json={})
            assert auth_error.status == 401 and auth_error.headers["Cache-Control"] == "no-store"
            for payload in [
                [], {"restaurant": "alpha"}, {"restaurant": "", "week": "current"},
                {"restaurant": "alpha", "week": "last"}, {"restaurant": "alpha", "week": []},
                {"restaurant": "alpha", "week": "current", "user_id": 3},
                {"restaurant": "abc\x00", "week": "current"},
            ]:
                assert (await client.post(path, headers=bearer, json=payload)).status == 400
            for body in [
                b'{"restaurant":"alpha","week":"current","week":"next"}',
                br'{"restaurant":"\ud800","week":"current"}', b'{"restaurant":', b' ' * 1025,
            ]:
                headers = {**bearer, "Content-Type": "application/json"}
                assert (await client.post(path, headers=headers, data=body)).status == 400
            assert not calls
            listing = await client.post(path, headers=bearer, json={})
            assert listing.status == 200 and (await listing.json())["restaurants"] == [{"key": "alpha", "name": "Альфа"}]
            assert (await client.post(path, headers=bearer, json={"restaurant": "alpha", "week": "next"})).status == 200
            assert (await client.post(path, headers=bearer, json={"restaurant": "foreign", "week": "current"})).status == 403
            assert calls == ["list", ("alpha", "next"), ("foreign", "current")]
            state["position"] = "HR-специалист"
            await workspace(True)
            for position in ("Сотрудник", "Специалист по стандартам", "Управляющий сменой", "Администратор"):
                state["position"] = position
                await workspace(False)
                assert (await client.post(path, headers=bearer, json={})).status == 403
            state["position"] = "Территориальный управляющий"
            monkeypatch.delenv("WOKKER_SCHEDULE_PUBLICATION_START")
            await workspace(False)
            assert (await client.post(path, headers=bearer, json={})).status == 404

    asyncio.run(check())
