"""Actual native employee HTTP registrar + synthetic peer, no DB/production."""
import asyncio
import copy
import os
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from routes import portal_pilot as portal,portal_session as session
from utils.native_employee_pilot import NativeEmployeePilot
from utils.portal_policy import Scope
from deploy.closed_portal_owner_off.employee_control_mount import (ControlMount,PAGE,REGISTRY,REPORT,SCOPE,READS,POSTS,
    ACTOR,scope_for,proof,response_shape,anonymous_control_shadow_only)
import pytest


USER=dict(user_id=99,position="Администратор",full_name="Fixture Owner",login="owner",
          is_admin=True,is_super_admin=True,is_fired=False,is_blocked=False,
          permissions={"control_access":True,"sales_access":True},restaurant_key="point-a",
          additional_restaurant_keys=[])
TU={**USER,"user_id":98,"position":"Территориальный управляющий","is_admin":False,"is_super_admin":False}
US={**USER,"user_id":97,"position":"Управляющий сменой","is_admin":False,"is_super_admin":False}
GUEST={**USER,"user_id":96,"position":"Тайный гость","is_admin":False,"is_super_admin":False}
COOKIE="A"*43
HEAD={"Host":session.PORTAL_HOST,"Origin":session.PORTAL_ORIGIN,
      "Cookie":session.PORTAL_COOKIE_NAME+"="+COOKIE}
ITEM=dict(id="1",restaurant="point-a",title="Fixture audit",category="audit",
          score=99,state="active",due_at=None,completed_at="2027-01-01T10:00:00+00:00")
DETAIL={"check":ITEM,"sections":[dict(title="fixture",earned=1,possible=1,score=100,passed=1,failed=0,unanswered=0)]}


class Peer:
    def __init__(self,state):
        self.state=state;self.calls=[];self.mode=""
    async def exchange(self,path,who,scope,body):
        self.calls.append((path,who,scope,body))
        assert set(who)==set(ACTOR) and "permissions" not in who
        if self.mode=="outage":raise OSError()
        if path==SCOPE:
            return 200,"2"*64 if self.mode=="scope_changed" else "1"*64,{}
        if self.mode=="revoked":self.state["user"]=None
        if self.mode=="role_changed":self.state["user"]={**US}
        if self.mode=="unsafe":return 200,"1"*64,{"checks":[{**ITEM,"guest_id":"x"}],"more":False}
        return 200,"1"*64,{"checks":[ITEM],"more":False} if path==REGISTRY else DETAIL


def test_native_entry_control_mount(monkeypatch):
    for k in ("WOKKER_PORTAL_PILOT","WOKKER_PORTAL_PRIMARY","WOKKER_NATIVE_EMPLOYEE_PILOT"):
        monkeypatch.setenv(k,"1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET","0123456789abcdef"*4)
    state={"user":copy.deepcopy(USER)}
    backend=NativeEmployeePilot(lambda:None,lambda:None)
    monkeypatch.setattr(backend,"allowed",lambda:True)
    key=session._session_db_key(COOKIE,session._portal_secret())
    mobile_key=session._session_db_key("m."+COOKIE,session._portal_secret())
    def resolve(value):
        return copy.deepcopy(state["user"]) if value in (key,mobile_key) else None
    monkeypatch.setattr(backend,"session_user",resolve)
    peer=Peer(state);mount=ControlMount(peer,fixture_only=True)
    async def sales_filter(user,prior,mobile):return prior
    @web.middleware
    async def original_closed_boundary(request,handler):
        # Equivalent closed fallback for non-Control paths; no real app/DB.
        if request.path in ("/api/portal/workspace","/api/portal/mobile/workspace") or request.path in READS|POSTS:
            return await handler(request)
        return web.Response(status=404)
    app=web.Application(middlewares=[original_closed_boundary])
    assert portal.register_portal_pilot(app,employee_pilot=backend,employee_workspace_filter=sales_filter,
                                        employee_control_filter=mount.workspace_filter,isolated_control_mount=True,isolated_sales_mount=True)
    mount.mount(app)
    async def run():
        async with TestClient(TestServer(app)) as client:
            async def post(path=REGISTRY,headers=HEAD,data=None):
                return await client.post(path,headers=headers,json={} if data is None else data)
            r=await client.get("/api/portal/workspace",headers=HEAD)
            ws=await r.json();assert r.status==200 and ws["connected_modules"]["control"]==PAGE
            assert ws["connected_modules"].get("sales") in ("/sales","/sales/mobile")
            assert "admin" not in ws["connected_modules"]
            page=await client.get(PAGE,headers=HEAD);assert page.status==200 and "portal-pilot/control.js" in await page.text()
            r=await post();assert r.status==200 and (await r.json())["checks"]==[ITEM]
            assert peer.calls[-2][0]==REGISTRY and peer.calls[-1][0]==SCOPE and peer.calls[-2][2] is Scope.NETWORK
            r=await post(REPORT,data={"id":"1"});assert r.status==200 and (await r.json())==DETAIL
            state["user"]=copy.deepcopy(TU)
            mobile={**HEAD,"Cookie":session.PORTAL_COOKIE_NAME+"=m."+COOKIE}
            r=await client.get("/api/portal/mobile/workspace",headers=mobile)
            assert r.status==200 and (await r.json())["connected_modules"]["control"]==PAGE
            r=await post(headers=mobile);assert r.status==200 and peer.calls[-2][2] is Scope.TERRITORY
            before=len(peer.calls)
            for denied in (US,GUEST,{**TU,"permissions":{}},{**TU,"is_blocked":True},{**TU,"is_fired":True}):
                state["user"]=copy.deepcopy(denied)
                r=await post();assert r.status==403
            assert len(peer.calls)==before
            state["user"]=copy.deepcopy(USER)
            for headers in ({**HEAD,"Origin":"https://bad.example"},{**HEAD,"X-Wokker-Portal":"control"},
                            {**HEAD,"Authorization":"Bearer forged"},{**HEAD,"Host":"bad.example"}):
                r=await post(headers=headers);assert r.status in (403,404)
            assert (await post(data={"actor":{"user_id":123}})).status==400
            assert (await post("/api/control/checks/complete")).status==404
            assert (await post("/api/portal/control/photo")).status==404
            assert (await post(REPORT,data={"id":"-1"})).status==400
            for mode,status in (("outage",503),("scope_changed",403),("revoked",401),("role_changed",403),("unsafe",503)):
                state["user"]=copy.deepcopy(USER);peer.mode=mode
                r=await post();assert r.status==status and "checks" not in await r.json()
            state["user"]=None;peer.mode=""
            assert (await post()).status==401
    asyncio.run(run())


def test_default_hold_and_response_restrictions():
    with pytest.raises(ValueError):ControlMount(Peer({}))
    assert scope_for(US) is Scope.NONE and scope_for(GUEST) is Scope.NONE
    assert response_shape(REPORT,DETAIL)
    assert not response_shape(REPORT,{**DETAIL,"payroll":[]})
    assert not response_shape(REGISTRY,{"checks":[{**ITEM,"photo":"raw"}],"more":False})
    expected=proof(b"k"*32,"ab"*16,REGISTRY,b"[]")
    assert expected!=proof(b"k"*32,"ac"*16,REGISTRY,b"[]")
    assert expected!=proof(b"k"*32,"ab"*16,REPORT,b"[]")

def test_exact_combined_sales_control_router_and_shadow_anonymous_gate(monkeypatch):
    from deploy.closed_portal_owner_off import private_employee_launcher as launch
    from employee_sales_mount import EmployeeSalesMount
    from employee_sales_scope import EmployeeSalesScope
    from sales_private_mount import BoundPreview
    from test_employee_sales_durable import fixture
    from unittest.mock import Mock,AsyncMock
    env=dict(launch.FLAGS,DATABASE_URL="postgresql://nobody@/no_legacy_db?host=/nonexistent-wokker-legacy",
             ADMIN_PASSWORD="unused-sentinel-only-not-an-account",
             WOKKER_PORTAL_SESSION_SECRET="0123456789abcdef"*4)
    for k,v in env.items():monkeypatch.setenv(k,v)
    forbidden=Mock(side_effect=AssertionError("anonymous route DB access"))
    backend=NativeEmployeePilot(forbidden,forbidden)
    preview=object.__new__(BoundPreview);preview.read=lambda:fixture()
    directory=AsyncMock(side_effect=AssertionError("anonymous route directory access"))
    sales=EmployeeSalesMount(preview,EmployeeSalesScope(directory))
    state={"user":None};peer=Peer(state);control=ControlMount(peer,fixture_only=True)
    app=launch.build(backend,sales_mount=sales,control_mount=control)
    app.middlewares.insert(0,anonymous_control_shadow_only)
    def count(method,path):
        return sum(r.method==method and r.resource.canonical==path for r in app.router.routes())
    for method,path in [*(("GET",p) for p in READS),*(("POST",p) for p in POSTS),
                        ("GET","/sales"),("GET","/sales/mobile"),("POST","/api/portal/sales/home-preview")]:
        assert count(method,path)==1,(method,path)
    assert count("GET","/control/mobile")==0 and count("GET","/control/reports")==0
    assert not any(r.resource.canonical.startswith("/api/portal/control/{") for r in app.router.routes())
    async def run():
        async with TestClient(TestServer(app)) as client:
            hdr={"Host":launch.HOST,"Origin":launch.ORIGIN}
            for p in sorted(READS|{"/sales","/sales/mobile","/api/portal/closed/sales/revenue-preview",
                                  "/api/portal/session","/api/portal/workspace","/api/portal/mobile/workspace"}):
                r=await client.get(p,headers=hdr,allow_redirects=False)
                assert r.status==401,(p,r.status)
            for p in POSTS:
                r=await client.post(p,headers=hdr,json={},allow_redirects=False)
                assert r.status==401,(p,r.status)
            assert (await client.post("/api/portal/login",headers=hdr,json={})).status==404
            assert (await client.get(PAGE,headers={**hdr,"Cookie":session.PORTAL_COOKIE_NAME+"="+COOKIE})).status==404
            for p in ("/control","/control/mobile","/control/reports","/api/control/checks/complete","/api/portal/control/photo"):
                r=await client.get(p,headers=hdr,allow_redirects=False);assert r.status==404
    asyncio.run(run())
    forbidden.assert_not_called();directory.assert_not_awaited();assert not peer.calls
    with pytest.raises(TypeError):portal.register_portal_pilot(web.Application(),isolated_control_mount=True)

def test_exact_caddy_shadow_delta():
    from pathlib import Path
    from deploy.closed_portal_owner_off.employee_control_shadow_off import candidate,shadow,GETS,POSTS,LIVE,SHADOW
    root=Path(__file__).resolve().parents[2]
    raw=(root/"deploy/wokker-maintenance-off/Caddyfile.employee-sales-pilot").read_bytes()
    proposed=candidate(raw);offline=shadow(raw,18089)
    assert all(proposed.split().count(p)==1 for p in GETS+POSTS)
    assert b"/sales /sales/mobile /api/portal/closed/sales/revenue-preview" in proposed
    assert b"/api/control/" not in proposed and b"/control/*" not in proposed
    assert LIVE in proposed and LIVE not in offline and str(SHADOW).encode() in offline
    assert b"bind 127.0.0.1" in offline and b"http://wokkeruser.ru:18089" in offline
    with pytest.raises(RuntimeError):candidate(raw+b"x")
