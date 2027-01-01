"""Actual registered read handlers and central session in a synthetic closed TLS fixture."""
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
def test_closed_gateway_actual_read_routes_only():
    if not shutil.which("openssl"):pytest.skip("TLS fixture requires openssl")
    env={k:os.environ[k] for k in ("PATH","SYSTEMROOT","SystemRoot","LANG") if k in os.environ}
    env.update(PYTHONDONTWRITEBYTECODE="1",PYTHON_DOTENV_DISABLED="1",ENV="development",
               DATABASE_URL="postgresql://fixture:fixture@127.0.0.1:1/unreachable",ADMIN_PASSWORD="fixture-only-not-real-password",
               WOKKER_CLOSED_READ_GATEWAY_FIXTURE="1",WOKKER_PORTAL_PILOT="1",WOKKER_PORTAL_PRIMARY="1",
               WOKKER_PORTAL_SESSION_SECRET="ab"*32)
    p=sp.run([sys.executable,str(Path(__file__).resolve())],cwd=ROOT,env=env,text=True,capture_output=True,timeout=60)
    assert p.returncode==0,p.stdout+p.stderr
    assert "CLOSED_REAL_HANDLERS_NINE_READS_SCOPE_REVOKE_NO_FALLBACK_OK" in p.stdout

async def exercise():
    sys.path.insert(0,str(ROOT))
    import asyncio
    import hashlib
    import hmac
    import json
    import ssl
    import tempfile
    import aiohttp
    from aiohttp import web
    from aiohttp.test_utils import TestServer,TestClient
    import dotenv
    dotenv.load_dotenv=lambda *a,**k:False
    import db
    from routes import portal_session as session, portal_control, portal_timesheet, timesheet, portal_orders,portal_pilot
    from utils.closed_read_gateway_off import EXACT,PEERS,FixtureBinding,mount_fixture,fixture_frame
    assert "app" not in sys.modules
    import importlib.util
    spec=importlib.util.spec_from_file_location("gateway_review_only",ROOT/"deploy/closed_gateway_off/review.py")
    review=importlib.util.module_from_spec(spec);spec.loader.exec_module(review)
    assert {(m,p):role for m,p,role in review.ROUTES}==EXACT
    assert {k:list(v[:2]) for k,v in PEERS.items()}=={k:v for k,v in review.PEERS.items() if k!="sales_current_HOLD"}
    cookie="Q"*43;key=session._session_db_key(cookie,session._portal_secret())
    owner=dict(user_id=99,login="lab01",position="Owner",is_admin=True,is_super_admin=True,is_fired=False,permissions={},restaurant_key="fixture")
    state=dict(active=True,user=dict(owner),epoch="a"*64,mode="ok")
    calls=[];entered=asyncio.Event();resume=asyncio.Event()
    def no_local(*a,**kw):raise AssertionError("Unexpected local DB fallback or startup")
    db.get_pool=db.get_conn=db.init_pool=db.init_async_pool=no_local
    portal_timesheet._sync_timesheet_restaurants=timesheet._sync_workspace_settings=no_local
    async def lookup(fn,*args):
        if fn is session._sync_get_session_user:return owner["user_id"] if args==(key,) and state["active"] else None
        if fn is session._sync_get_user:return dict(state["user"]) if args==(owner["user_id"],) else None
        if fn is session._sync_delete_session:state["active"]=False;return None
        raise AssertionError("Unexpected auth operation")
    session._run=lookup
    async def scope(user,call):
        assert user["user_id"]==99
        return state["epoch"]  # fixture-only independently supplied authority epoch
    async def transport(call):
        assert (call.endpoint,call.peer_uid,call.limit)==PEERS[call.role] and EXACT[call.method,call.path]==call.role
        raw=call.payload;v=json.loads(raw)
        assert cookie.encode() not in raw and b"password" not in raw and b"Authorization" not in raw
        if call.role=="control":assert set(v[0])=={"user_id","position","is_admin","is_super_admin"} and v[0]["user_id"]==99 and v[1]=="network"
        elif call.role=="tabell":assert v["user_id"]==99 and set(v)=={"user_id","position","is_admin","is_super_admin","permissions","is_fired","restaurant_key"}
        else:assert v[0]==99 and type(v[1])is dict
        nonce="c"*32;secret=b"x"*32
        frame,payload,_=fixture_frame(call,nonce,secret).split(b"\n")
        path,proof=json.loads(frame);assert path==call.path and payload==raw
        material=json.dumps(["POST",call.path,"",nonce,hashlib.sha256(raw).hexdigest()],ensure_ascii=True,separators=(",",":")).encode()
        assert proof==nonce+"."+hmac.new(secret,material,hashlib.sha256).hexdigest()
        calls.append(call.path)
        if state["mode"]=="fail":raise OSError("fixture peer unavailable")
        if state["mode"]=="pause":
            entered.set();await resume.wait()
        if call.role=="control":return 200,{"fixture_only":True}
        if call.role=="orders":return 200,{"data":{"fixture_only":True}}
        if call.path.endswith("/restaurants"):return 200,[{"key":"fixture","name":"Fixture","internal":"redacted"}]
        return 200,{"name":"Fixture","revision":1}
    app=web.Application()
    # Existing route registrars, no app.py, no startup/cleanup/worker/DB.
    session.register_portal_session_routes(app)
    portal_control.register_control(app,ROOT/"frontend")
    portal_timesheet.register_timesheet(app,ROOT/"frontend")
    app.router.add_get("/api/timesheet/workspace",timesheet.handle_workspace_settings,allow_head=False)
    portal_orders.register_orders(app,ROOT/"frontend",portal_pilot.orders_allowed)
    mount_fixture(app,FixtureBinding(transport,scope))
    with tempfile.TemporaryDirectory() as d:
        cert=Path(d)/"cert.pem";secret=Path(d)/"key.pem"
        sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=localhost","-addext","subjectAltName=IP:127.0.0.1","-keyout",str(secret),"-out",str(cert)],stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,secret)
        trust=ssl.create_default_context(cafile=str(cert))
        server=TestServer(app,host="127.0.0.1");await server.start_server(ssl=tls)
        client=TestClient(server,connector=aiohttp.TCPConnector(ssl=trust));await client.start_server()
        try:
            headers={"Host":session.PORTAL_HOST,"Origin":session.PORTAL_ORIGIN,"Cookie":f"{session.PORTAL_COOKIE_NAME}={cookie}"}
            async def req(method,path,extra=None):
                return await client.request(method,path,headers={**headers,**(extra or {})},json={} if method=="POST" else None,allow_redirects=False)
            for method,path in EXACT:
                r=await req(method,path);assert r.status==200,(path,r.status,await r.text())
                result=await r.json();assert "internal" not in json.dumps(result)
            assert len(calls)==9
            for method,path,extra in [
                ("POST","/api/portal/timesheet/matrix",{}),("POST","/api/portal/orders/submit",{}),
                ("POST","/api/orders/setup",{}),("POST","/api/portal/login",{}),
                ("GET","/admin",{}),("POST","/api/portal/closed/sales-current",{}),
                ("POST","/api/portal/control/registry",{"Authorization":"Bearer fixture"}),
                ("GET","/api/timesheet/workspace",{"X-Wokker-Portal":"timesheet"}),
                ("POST","/api/portal/control/registry",{"Forwarded":"host=wrong.invalid"}),
                ("POST","/api/portal/control/registry",{"Host":"wrong.invalid"}),
                ("POST","/api/portal/control/registry?x=1",{})]:
                r=await req(method,path,extra);assert r.status==404
            assert len(calls)==9
            r=await req("POST","/api/portal/control/registry",{"Origin":"https://wrong.invalid"});assert r.status==401
            state["user"]=dict(owner,is_super_admin=False,is_admin=False,position="Сотрудник",permissions={})
            for method,path in [("POST","/api/portal/control/registry"),("GET","/api/timesheet/workspace"),("POST","/api/portal/orders/setup")]:
                r=await req(method,path);assert r.status==403,(path,r.status,await r.text())
            assert len(calls)==9
            state["user"]=dict(owner,position="Тайный гость")
            r=await req("POST","/api/portal/control/registry");assert r.status==401
            state["user"]=dict(owner);state["mode"]="fail"
            r=await req("POST","/api/portal/orders/setup");assert r.status==503
            state["mode"]="pause";entered.clear();resume.clear()
            pending=asyncio.create_task(req("POST","/api/portal/orders/history"))
            await asyncio.wait_for(entered.wait(),timeout=3)
            logout=await req("POST","/api/portal/logout");assert logout.status==200
            resume.set();r=await pending;assert r.status==401 and "fixture_only" not in await r.text()
            state["active"]=True;entered.clear();resume.clear()
            pending=asyncio.create_task(req("GET","/api/timesheet/workspace"))
            await asyncio.wait_for(entered.wait(),timeout=3);state["epoch"]="b"*64;resume.set()
            r=await pending;assert r.status==403 and "Fixture" not in await r.text()
            state["mode"]="ok"
            r=await req("POST","/api/portal/control/report");assert r.status==200
        finally:await client.close()
    print("CLOSED_REAL_HANDLERS_NINE_READS_SCOPE_REVOKE_NO_FALLBACK_OK")

if __name__=="__main__":
    import asyncio
    asyncio.run(exercise())
