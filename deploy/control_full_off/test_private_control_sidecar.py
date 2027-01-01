"""Actual local Unix socket/private auth and original handlers, synthetic only."""
import asyncio,json,os,tempfile
from pathlib import Path
from aiohttp import ClientSession,UnixConnector,web
from deploy.control_full_off import private_control_sidecar as w,native_authority as a
w.fixture_environment()
from routes import control
from deploy.control_full_off.original_contract import route_review
TU={"user_id":187654321,"position":"Территориальный управляющий","full_name":"Тестовый ТУ","is_admin":False,"is_super_admin":False,"is_blocked":False,"is_fired":False,"permissions":{"control_access":True}}
GUEST=dict(TU,user_id=187654322,position="Тайный гость")
async def main():
    key=b"f"*32
    drift=[False]
    async def resolve(uid,client):
        if uid==w.OWNER["user_id"]:return dict(w.OWNER,is_blocked=drift[0]),None
        if uid==TU["user_id"]:return dict(TU),["fixture-a"] if client=="mobile" else None
        if uid==GUEST["user_id"]:return dict(GUEST),[]
        return None,None
    app=w.build_fixture_app(w.FixturePool(),resolve,key,os.getuid())
    # All original 76 APIs are registered; route authority remains independent.
    registered={(r.method,r.resource.canonical) for r in app.router.routes()}
    assert len([r for r in w.MANIFEST["routes"] if (r["method"],(r["path"].split("{")[0]+"{id}" if "{id:" in r["path"] else r["path"])) in registered or (r["method"],r["path"]) in registered])==76
    with tempfile.TemporaryDirectory() as td:
        sock=str(Path(td)/"control.sock");runner=web.AppRunner(app,access_log=None);await runner.setup();site=web.UnixSite(runner,sock);await site.start()
        try:
            async with ClientSession(connector=UnixConnector(path=sock)) as http:
                owner=a.authorize(w.OWNER,"desktop",None);mob=a.authorize(w.OWNER,"mobile",None);tu=a.authorize(TU,"mobile",("fixture-a",))
                async def req(path,authority=owner,uid=w.OWNER["user_id"],body=b"{}",method="POST",signed=True,headers=None,**kw):
                    h={"Content-Type":"application/json"} if method=="POST" else {}
                    if signed:h.update(w.envelope(key,method,path,body,uid,authority.client,authority.pin,**kw))
                    if headers:h.update(headers)
                    async with http.request(method,"http://control"+path,data=body if method=="POST" else None,headers=h) as res:
                        return res.status,await res.read(),dict(res.headers)
                st,b,h=await req("/api/control/me");assert st==200 and json.loads(b)["full_name"]==w.OWNER["full_name"] and "Set-Cookie" not in h
                st,b,_=await req("/api/control/restaurants");assert st==200 and len(json.loads(b)["restaurants"])==2
                st,b,_=await req("/api/control/templates");assert st==200 and json.loads(b)["templates"][0]["id"]==7
                st,b,_=await req("/api/control/settings");assert st==200 and json.loads(b)["scope"]=="network"
                st,b,_=await req("/api/control/checks/report",body=b'{"id":"bad"}');assert st==400
                for path in ("/api/control/checks/draft","/api/control/checks/draft/save","/api/control/notifications","/api/control/login","/api/control/email/settings/save","/api/control/guest/logout"):
                    assert (await req(path))[0]==403
                assert (await req("/api/control/me",signed=False))[0]==403
                nonce="a"*64;assert (await req("/api/control/me",nonce=nonce))[0]==200;assert (await req("/api/control/me",nonce=nonce))[0]==403
                assert (await req("/api/control/me",issued=0))[0]==403
                assert (await req("/api/control/me",headers={w.MAC_HEADER:"0"*64}))[0]==403
                assert (await req("/api/control/me",headers={"Authorization":"Bearer forged"}))[0]==403
                assert (await req("/api/control/me",uid=TU["user_id"]))[0]==403
                assert (await req("/api/control/me",uid=GUEST["user_id"]))[0]==403
                assert (await req("/api/control/me",authority=tu,uid=TU["user_id"]))[0]==200
                assert (await req("/api/control/restaurants",authority=tu,uid=TU["user_id"]))[0]==403
                assert (await req("/api/control/me",authority=mob))[0]==200
                drift[0]=True;assert (await req("/api/control/me"))[0]==403;drift[0]=False
                st,b,_=await req("/control",method="GET",body=b"");assert st==200 and b'wokker-portal' in b and b'hidden inert' in b
                st,b,_=await req("/mobile/control",authority=mob,method="GET",body=b"");assert st==200 and b'data-portal-control-context' in b and b'id="login" hidden' in b
                st,b,_=await req("/control.css",method="GET",body=b"");assert st==200 and b==w.asset("frontend/control.css")
                st,b,_=await req("/control/operational",method="GET",body=b"");assert st==200 and b'wokker-portal' in b
                st,b,_=await req("/control-operational.js",method="GET",body=b"");assert st==200 and b"headers['X-Wokker-Portal']='control'" in b
                assert (await req("/mobile/control",method="GET",body=b""))[0]==403
        finally:await runner.cleanup()
    print("CONTROL_ORIGINAL_PRIVATE_UNIX_HMAC_SCOPE_FIXTURE_OK")
if __name__=="__main__":
    route_review();asyncio.run(main())
