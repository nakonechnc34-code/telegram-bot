"""OFF optional owner-only read adapter. No root request or command path.
The portal must mount only the exact root-owned status projection read-only.
No separate authentication source or broad admin role aliases.
"""
import json,os,stat
from datetime import datetime,timezone
from pathlib import Path
FILE=Path("/run/wokker-management-status-v1/status.json")
HEADERS={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"no-referrer"}
UNITS={"portal","sales_web","sales_reader","core"}
ACTIVE={"active","inactive","activating","deactivating","failed","reloading","maintenance","unknown"}
SUB={"running","dead","failed","start","stop","exited","auto-restart","reload","start-pre","stop-sigterm","stop-post","stop-sigkill","unknown"}
RESULT={"success","exit-code","signal","timeout","core-dump","watchdog","resources","protocol","start-limit-hit","oom-kill","unknown"}
PHASES={"OFF","HOLD","STAGED","REVIEWED","APPLY_IN_PROGRESS","APPLIED","ROLLED_BACK","HELD","UNCERTAIN"}
MARKERS={
 "core":{"CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE","PRIVATE_COMBINED_METRICS_STAGED","WAIT_DURABLE_COOLDOWN","STOP_APPROVED_UPDATE_DRAIN"},
 "sales_web":{"SALES_STATIC_ASSETS_HOTFIX_HTTPS_READY_PRIMARY_WORKER_PRESERVED","SALES_STATIC_ASSETS_HOTFIX_ROLLBACK_OLD_SIDECAR_READY_PRIMARY_WORKER_PRESERVED","HOLD_SALES_STATIC_ASSETS_PORTAL_HOTFIX"},
}
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def pairs(v):
    d=dict(v);need(len(v)==len(d));return d
def validate(q,clock=None):
    need(type(q)is dict and set(q)=={"format","observed_at","units","releases","recent_marker_counts","management_write_api","provider_calls"} and q["format"]=="WOKKER_MANAGEMENT_STATUS_V1" and q["management_write_api"] is q["provider_calls"] is False)
    stamp=datetime.fromisoformat(q["observed_at"]);clock=clock or datetime.now(timezone.utc);need(stamp.tzinfo is not None and 0<=(clock-stamp).total_seconds()<=180)
    need(type(q["units"])is dict and set(q["units"])==UNITS)
    for v in q["units"].values():need(type(v)is dict and set(v)=={"active","sub","result"} and v["active"] in ACTIVE and v["sub"] in SUB and v["result"] in RESULT)
    r=q["releases"];need(type(r)is dict and set(r)=={"sales-static-assets-v1"} and r["sales-static-assets-v1"] in PHASES)
    m=q["recent_marker_counts"];need(type(m)is dict and set(m)==set(MARKERS))
    for k,v in m.items():
        if v is not None:need(type(v)is dict and set(v)==MARKERS[k] and all(type(n)is int and 0<=n<=100 for n in v.values()))
    return q
def read():
    p=FILE;d=p.parent.lstat();need(p.resolve()==p and d.st_uid==0 and d.st_gid==19002 and stat.S_ISDIR(d.st_mode) and stat.S_IMODE(d.st_mode)==0o750)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(s.st_uid==0 and s.st_gid==19002 and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o440 and s.st_nlink==1 and 0<s.st_size<=10000)
        b=f.read(10001);need(len(b)==s.st_size)
    return validate(json.loads(b,object_pairs_hook=pairs))
def owner(user,owner_user_id,staff):
    from psycopg2.extras import RealDictRow
    return type(user) in (dict,RealDictRow) and type(owner_user_id)is int and owner_user_id>0 and type(user.get("user_id"))is int and user["user_id"]==owner_user_id and user.get("is_super_admin") is True and user.get("is_blocked") is False and user.get("is_fired") is False and staff(user)
def mount(app,owner_user_id,*,enabled=False):
    from aiohttp import web
    if enabled is not True:raise RuntimeError("HOLD_MANAGEMENT_STATUS_OFF")
    need(type(owner_user_id)is int and owner_user_id>0)
    path="/api/portal/owner/management/status"
    need(not any(r.resource.canonical==path for r in app.router.routes()))
    async def route(req):
        from routes import portal_session as central
        try:
            if req.query_string:return web.Response(status=400,headers=HEADERS)
            user=await central.get_portal_session_user(req)
            if user is None:return web.Response(status=401,headers=HEADERS)
            if not owner(user,owner_user_id,central._staff_account):return web.Response(status=403,headers=HEADERS)
            data=read()
            again=await central.get_portal_session_user(req)
            if again is None:return web.Response(status=401,headers=HEADERS)
            if not owner(again,owner_user_id,central._staff_account):return web.Response(status=403,headers=HEADERS)
            return web.json_response(data,headers=HEADERS)
        except Exception:return web.Response(status=503,headers=HEADERS)
    app.router.add_get(path,route,allow_head=False)
