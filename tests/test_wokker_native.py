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
