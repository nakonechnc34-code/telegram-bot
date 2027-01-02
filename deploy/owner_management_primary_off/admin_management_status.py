"""Admin-specific read-only projection adapter derived from exact #1173."""
import json,os,stat
from pathlib import Path
from aiohttp import web
import owner_management_status_donor as donor
FILE=Path("/run/wokker-portal-management-status-v1/status.json")
GID=19002
PATH="/api/portal/owner/management/status";METRICS="/api/portal/owner/management/metrics";PAGE="/management"
ASSETS={"/management.css":("management.css","text/css"),"/management.js":("management.js","application/javascript")}
READS=frozenset({PATH,METRICS,PAGE}|set(ASSETS))
HERE=Path(__file__).resolve().parent
CSP="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'; object-src 'none'"
def read_file(p,limit=10000):
    d=p.parent.lstat()
    donor.need(p.resolve()==p and d.st_uid==0 and d.st_gid==GID and stat.S_ISDIR(d.st_mode) and stat.S_IMODE(d.st_mode)==0o750)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        donor.need(s.st_uid==0 and s.st_gid==GID and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o440 and s.st_nlink==1 and 0<s.st_size<=limit)
        b=f.read(limit+1);donor.need(len(b)==s.st_size)
    return json.loads(b,object_pairs_hook=donor.pairs)
def read():return donor.validate(read_file(FILE))
def read_metrics():
    from admin_management_metrics_schema import validate
    return validate(read_file(FILE.with_name("metrics.json"),16000))
class AdminManagementMount:
    READS=READS
    def __init__(self,owner_user_id,*,enabled=False):
        donor.need(enabled is True and type(owner_user_id)is int and owner_user_id>0)
        self.owner_user_id=owner_user_id
    def mount(self,app):
        donor.need(not any(r.resource.canonical in READS for r in app.router.routes()))
        async def route(req):
            from routes import portal_session as central
            try:
                if req.query_string:return web.Response(status=400,headers=donor.HEADERS)
                user=await central.get_portal_session_user(req)
                if user is None:return web.Response(status=401,headers=donor.HEADERS)
                if not donor.owner(user,self.owner_user_id,central._staff_account):return web.Response(status=403,headers=donor.HEADERS)
                data=read() if req.path==PATH else read_metrics()
                again=await central.get_portal_session_user(req)
                if again is None:return web.Response(status=401,headers=donor.HEADERS)
                if not donor.owner(again,self.owner_user_id,central._staff_account):return web.Response(status=403,headers=donor.HEADERS)
                return web.json_response(data,headers=donor.HEADERS)
            except Exception:return web.Response(status=503,headers=donor.HEADERS)
        async def page(req):
            from routes import portal_session as central
            user=await central.get_portal_session_user(req)
            if user is None:return web.Response(status=303,headers={**donor.HEADERS,"Location":"/"})
            if not donor.owner(user,self.owner_user_id,central._staff_account):return web.Response(status=403,headers=donor.HEADERS)
            return web.Response(body=(HERE/"management.html").read_bytes(),content_type="text/html",charset="utf-8",headers={**donor.HEADERS,"Content-Security-Policy":CSP})
        async def asset(req):
            file,mime=ASSETS[req.path];return web.Response(body=(HERE/file).read_bytes(),content_type=mime,charset="utf-8",headers=donor.HEADERS)
        app.router.add_get(PATH,route,allow_head=False);app.router.add_get(METRICS,route,allow_head=False);app.router.add_get(PAGE,page,allow_head=False)
        for path in ASSETS:app.router.add_get(path,asset,allow_head=False)
