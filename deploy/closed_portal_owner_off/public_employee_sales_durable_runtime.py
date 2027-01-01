"""Separate durable employee Sales public preview candidate. Actual activation HOLD.

Reuse exact native employee auth/secret/session store and Caddy kernel peer.
New protected Sales receipt/role/source and explicit separate approval.
"""
import argparse,asyncio,hashlib,json,os,re,sys,traceback,signal
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path("/app/deploy/closed_portal_owner_off")
UID=19002
ENTRY_SHA="d2149358d6df7855d647615397bf0bbcb62179206738750e102e34b080f818f0"
CADDY_SHA="ad0464b63ba8066f8d10d6764c67f72ace41e1f9b21523afe93587e091f8f52e"
PINS={
 "deploy/closed_portal_owner_off/private_employee_launcher.py": "be9eac355d935ee4b9a4bc6b5c2299782218017ac6ca43afc213c6336e6a3066",
 "deploy/closed_portal_owner_off/employee_sales_scope.py": "8677207b81ee583fca8f3a4769161c9d3a9a143314a208ea28afdb3e4976fc8e",
 "deploy/closed_portal_owner_off/employee_sales_mount.py": "9f2df61f2e90342a05f8f7640818374522a693113801a6c6688a20f821a6550c",
 "deploy/closed_portal_owner_off/employee_sales_directory.py": "ad5986452688f6e7c2b66661811562020ee5c2fc8088311782e697eba6d87d6f",
 "routes/portal_pilot.py": "8888b10104744d00921268b87628164e5f06c926f864d40699e4a4fa127170bf",
 "deploy/closed_portal_owner_off/sales_private_mount.py": "8b472957a9aa5a0e0515e03e9d186b73be18874cd98111a4c08b7765bc34e5ee"
}
KEYS=set("format mode runtime_uid runtime_gid auth_entry_receipt_sha256 directory_peer_receipt_sha256 preview_path preview_sha256 transfer_receipt_sha256 public_approval_pin caddy_config_sha256 runtime_source_sha256 created_at release_plan_pin public_ingress sales_public metrics_qualified business_writes historical_peer_enabled".split())
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def pairs(xs):
    d=dict(xs);need(len(d)==len(xs));return d
def stamp(s):d=datetime.fromisoformat(s);need(d.utcoffset()==timedelta(0));return d
def parse(raw,auth_raw,auth,now):
    s=json.loads(raw,object_pairs_hook=pairs)
    need(type(s)is dict and set(s)==KEYS and s["format"]=="WOKKER_EMPLOYEE_SALES_DURABLE_PREVIEW_V1"
      and s["mode"]=="EXISTING_NATIVE_EMPLOYEE_SCOPED_REVENUE_DURABLE" and s["runtime_uid"]==s["runtime_gid"]==UID
      and s["auth_entry_receipt_sha256"]==sha(auth_raw)
      and all(pin(s[k]) for k in ("directory_peer_receipt_sha256","preview_sha256","transfer_receipt_sha256","public_approval_pin","release_plan_pin"))
      and s["public_approval_pin"]!=auth["public_approval_pin"]
      and s["runtime_source_sha256"]==sha(Path(__file__).read_bytes()) and s["caddy_config_sha256"]==CADDY_SHA
      and s["public_ingress"] is s["sales_public"] is True
      and s["metrics_qualified"] is s["business_writes"] is s["historical_peer_enabled"] is False
      and s["preview_path"]=="/mnt/wokker-db-secure/sales-employee-preview-v1/preview.json")
    start=stamp(s["created_at"]);need(start<=now)
    return s
async def anonymous_shadow_only(request,handler):
    from aiohttp import web
    if request.method!="GET" or request.headers.getall("Cookie",[]) or request.headers.getall("Authorization",[]):
        return web.Response(status=403,headers={"Cache-Control":"no-store"})
    return await handler(request)
def main():
    a=argparse.ArgumentParser();a.add_argument("--receipt",required=True);a.add_argument("--sales-receipt",required=True);a.add_argument("--check-only",action="store_true");a.add_argument("--shadow-http",action="store_true");v=a.parse_args()
    need(not (v.check_only and v.shadow_http))
    if v.check_only:signal.alarm(40)
    if v.shadow_http:signal.alarm(80)
    need(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID and set(os.getgroups())<={UID})
    sys.path[:0]=[str(ROOT),"/run"]
    import public_employee_durable_runtime as entry
    need(sha(Path(entry.__file__).read_bytes())==ENTRY_SHA and sha(entry.GUARD.read_bytes())==entry.GUARD_SHA)
    for path,expected in entry.FILES.items():
        if path in PINS:continue
        raw=(Path("/app")/path).read_bytes();need(hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==expected)
    for path,expected in entry.OVERLAYS.items():
        if path not in PINS:need(sha((Path("/app")/path).read_bytes())==expected)
    for path,expected in PINS.items():need(sha((Path("/app")/path).read_bytes())==expected)
    import private_employee_launcher as launch
    import launcher as inherited
    import public_proxy_guard_off as guard
    from sales_private_mount import BoundPreview
    from employee_sales_scope import EmployeeSalesScope
    from employee_sales_mount import EmployeeSalesMount
    from employee_sales_directory import DirectoryPeer,ROLE
    auth_raw=entry.read_receipt(v.receipt);auth=entry.parse(auth_raw)
    s=parse(entry.read_receipt(v.sales_receipt),auth_raw,auth,datetime.now(timezone.utc))
    preview=BoundPreview(s["preview_path"],s["preview_sha256"],UID)
    need(preview.read()["transfer_receipt_sha256"]==s["transfer_receipt_sha256"])
    entry.verify_socket(auth)
    # Exact same existing HMAC secret. No session rotation/reset during switch.
    launch.prepare(auth["session_secret"])
    from utils.native_employee_pilot import NativeEmployeePilot
    from utils.sales_directory import is_sales_office
    l=inherited.checked_factory(entry.LOGIN,str(entry.PG),55432,"postgres")
    ss=inherited.checked_factory(entry.SESSION,str(entry.PG),55432,"postgres")
    directory=inherited.checked_factory(ROLE,str(entry.PG),55432,"postgres")
    entry.verify_role(l,entry.LOGIN,auth["target_db_oid"]);entry.verify_role(ss,entry.SESSION,auth["target_db_oid"]);entry.verify_socket(auth)
    peer=DirectoryPeer(directory,auth["target_db_oid"])
    rows=peer.read_sync()
    need(len({r["key"] for r in rows})==len(rows)
      and {r["key"] for r in rows if r["active"] is True and not is_sales_office(r["name"],r["key"])}==set(preview.read()["names"]))
    app=launch.build(NativeEmployeePilot(l,ss),sales_mount=EmployeeSalesMount(preview,EmployeeSalesScope(peer.read)))
    app.middlewares.insert(0,guard.middleware(auth["proxy_uid"],global_max=20))
    wanted={("GET","/sales"),("GET","/sales/mobile"),("GET","/api/portal/closed/sales/revenue-preview"),("POST","/api/portal/launch"),("POST","/api/portal/sales/home-preview")}
    got=[(r.method,r.resource.canonical) for r in app.router.routes()]
    need(all(got.count(route)==1 for route in wanted) and ("GET","/portal-pilot/sales") not in got and ("POST","/api/portal/sales/{operation}") not in got)
    print("PUBLIC_EMPLOYEE_SALES_DURABLE_SCOPED_REVENUE_ONLY_PRECHECK_OK",flush=True)
    if v.check_only:
        print("EMPLOYEE_SALES_SHADOW_CHECK_OK_NO_SOCKET_NO_PROVIDER",flush=True);return 0
    if v.shadow_http:
        from aiohttp import web
        entry.HTTP=Path("/run/wokker-employee-sales-shadow-http-v3/portal.sock")
        app.middlewares.insert(0,web.middleware(anonymous_shadow_only))
    asyncio.run(entry.serve(app,auth["proxy_uid"]));return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:
        print("HOLD_PUBLIC_EMPLOYEE_SALES_DURABLE_PRECHECK",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
