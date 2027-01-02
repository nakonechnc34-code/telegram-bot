"""OFF exact guest-held native entry runtime after approved Sales peer ACL.
Original immutable guest receipt remains authoritative; only composed socket check differs."""
import argparse,asyncio,hashlib,json,os,re,sys,traceback,signal,stat
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path("/app/deploy/closed_portal_owner_off")
UID=19002
BASE_SHA="75797bee9832d06f5013c4c3c5fd7e848a8a851261a5a8722acfb46d0f581912"
ANDROID_SHA="df487a19bde5a63c749f04782fb46c00af1adb49ea02d0b4e2dec7e4b9143efb"
ASSETS={"frontend/portal-pilot.js":"b2514a968515ba7a0bc0e5117f0e2cbfc37d097997db7864bde20ff527a34848","frontend/portal-mobile.js":"e00870e7698f992d04136535c904a2b68fc2dbc15a24c47ed609331bb2d2198b"}
MOUNT_SHA="2dbe86f061aa896bc86923b28d3690e9e2410c43a8f1ad89acef9fd205eaceef"
GUARD_SHA="2ae051ab1c28c8c80d5b6ffa15c7445216f59a1cd97cdc48a0b791886c00178a"
CADDY_SHA="4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f"
TOKEN_SHA="c0de2778e2174d75cc121008f3a002295963e3336191e97f2154e71afbc0f4ef"
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def pairs(xs):
    d=dict(xs);need(len(d)==len(xs));return d
def verify_composed_socket(entry,auth):
    """Exact approved Sales peer ACL, with every original identity check.
    Existing durable runtime is immutable; its old native-only ACL assertion
    cannot be used after the separately reviewed #1150 Sales ACL delta.
    CONTROL stays BASELINE for this release.
    """
    import struct
    pg=entry.PG;d=pg.lstat();s=(pg/".s.PGSQL.55432").lstat();u=0xffffffff
    expected=struct.pack("<I",2)+b"".join(struct.pack("<HHI",tag,perm,n) for tag,perm,n in (
        (1,7,u),(2,1,10008),(2,1,UID),(4,0,u),(16,1,u),(32,0,u)))
    need(pg.resolve()==pg and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(s.st_mode)
         and stat.S_IMODE(d.st_mode)==0o710 and stat.S_IMODE(s.st_mode)==0o777
         and os.getxattr(pg,entry.ACL_XATTR,follow_symlinks=False)==expected
         and auth["socket_identity"]=={"dir_device":d.st_dev,"dir_inode":d.st_ino,"dir_uid":d.st_uid,"dir_gid":d.st_gid,
            "socket_device":s.st_dev,"socket_inode":s.st_ino,"socket_uid":s.st_uid,"socket_gid":s.st_gid})
async def anonymous_shadow_only(request,handler):
    from aiohttp import web
    if request.method!="GET" or request.headers.getall("Cookie",[]) or request.headers.getall("Authorization",[]):
        return web.Response(status=403,headers={"Cache-Control":"no-store"})
    return await handler(request)
MANAGEMENT=Path("/run/wokker-portal-management-source-v1")
MANAGEMENT_BLOBS={"owner_management_status_donor.py":"031eef833b9f7602b056b0952cf57b53d74dccf7","admin_management_status.py":"077033bd6ba720cc16d98a2daf6733317ca86d88","admin_management_metrics_schema.py":"6e24c93250730fceb6ae9211cb670e64930885f5","management.html":"0158bd0ac2e8eef26a7d534e46a9dabd344bb9b0","management.css":"7c6e453d998753c2a7588769e04565decd17c6d1","management.js":"514dbcddb8ab572b952b5369abcd40c4d01bbce7"}
def management_mount(app):
    d=MANAGEMENT.lstat();need(MANAGEMENT.resolve()==MANAGEMENT and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o750)
    need({p.name for p in MANAGEMENT.iterdir()}==set(MANAGEMENT_BLOBS)|{"owner.json"})
    for n,pin0 in MANAGEMENT_BLOBS.items():
        p=MANAGEMENT/n;s=p.lstat();need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_gid==UID and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o440 and 0<s.st_size<100000)
        raw=p.read_bytes();need(hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()==pin0)
    p=MANAGEMENT/"owner.json";s=p.lstat();need(p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_gid==UID and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o440 and 0<s.st_size<2048)
    q=json.loads(p.read_bytes(),object_pairs_hook=pairs);need(type(q)is dict and set(q)=={"format","owner_user_id","source_blobs","approval_sha256","write_api"} and q["format"]=="WOKKER_OWNER_MANAGEMENT_PRIMARY_V1" and type(q["owner_user_id"])is int and q["owner_user_id"]>0 and q["source_blobs"]==MANAGEMENT_BLOBS and pin(q["approval_sha256"]) and q["write_api"] is False)
    sys.path.insert(0,str(MANAGEMENT))
    from admin_management_status import AdminManagementMount
    AdminManagementMount(q["owner_user_id"],enabled=True).mount(app)
def main():
    a=argparse.ArgumentParser();a.add_argument("--receipt",required=True);a.add_argument("--sales-receipt",required=True);a.add_argument("--ui-receipt",required=True);a.add_argument("--android-receipt",required=True);a.add_argument("--guest-assets-receipt",required=True);a.add_argument("--check-only",action="store_true");a.add_argument("--shadow-http",action="store_true");v=a.parse_args()
    need(not (v.check_only and v.shadow_http))
    if v.check_only:signal.alarm(40)
    if v.shadow_http:signal.alarm(80)
    need(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID and set(os.getgroups())<={UID})
    sys.path[:0]=[str(ROOT),"/run"]
    import public_employee_guest_held_runtime as original_guest
    need(sha(Path(original_guest.__file__).read_bytes())=="279a6437fa998a3331f90e30cb2ed93ed05c8f4198a6a02855c3b4695230f3a3")
    import public_employee_sales_ui_runtime as base
    need(sha(Path(base.__file__).read_bytes())==BASE_SHA)
    import public_employee_android_runtime as android_base
    need(sha(Path(android_base.__file__).read_bytes())==ANDROID_SHA)
    PINS=dict(base.PINS,**ASSETS);ENTRY_SHA=base.ENTRY_SHA
    need(sha((ROOT/"android_existing_native_mount.py").read_bytes())==MOUNT_SHA and sha((ROOT/"public_employee_android_guard.py").read_bytes())==GUARD_SHA and sha(Path("/app/utils/wokker_native_token.py").read_bytes())==TOKEN_SHA)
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
    from sales_private_mount import BoundPreview
    from employee_sales_scope import EmployeeSalesScope
    from employee_sales_mount import EmployeeSalesMount
    from employee_sales_directory import DirectoryPeer,ROLE
    auth_raw=entry.read_receipt(v.receipt);auth=entry.parse(auth_raw)
    sales_raw=entry.read_receipt(v.sales_receipt)
    s=base.parse(sales_raw,auth_raw,auth,datetime.now(timezone.utc));ui_raw=entry.read_receipt(v.ui_receipt);ui=base.parse_ui(ui_raw,sales_raw,False)
    android_raw=entry.read_receipt(v.android_receipt);android_base.parse_android(android_raw,ui_raw,False)
    original_guest.parse_guest(entry.read_receipt(v.guest_assets_receipt),android_raw,v.shadow_http)
    from sales_visual_preview import ASSETS as SALES_VISUAL_ASSETS,asset
    for name in SALES_VISUAL_ASSETS:asset(name)
    print("PUBLIC_EMPLOYEE_SALES_UI_OVERLAY_PINS_OK",flush=True)
    f=ui["fresh_source"];preview=BoundPreview(f["preview_path"],f["preview_sha256"],UID);doc=preview.read()
    need(doc["transfer_receipt_sha256"]==f["transfer_receipt_sha256"] and doc["source_index_sha256"]==f["source_review_sha256"] and doc["source_candidate_sha256"]==f["candidate_sha256"] and doc["source_scope_sha256"]==f["scope_sha256"] and doc["projection_sha256"]==f["projection_sha256"] and doc["observed_at"]==f["observed_at"] and len(doc["names"])==14)
    coverage=[point["coverage"] for d in doc["days"] for point in d["points"]]
    need(coverage.count("PRESENT")==f["present_count"] and coverage.count("UNKNOWN_NO_ROWS")==f["unknown_count"])
    verify_composed_socket(entry,auth)
    # Exact same existing HMAC secret. No session rotation/reset during switch.
    launch.prepare(auth["session_secret"])
    import public_employee_android_guard as guard
    from android_existing_native_mount import AndroidSession,AndroidMount,READS,POSTS
    from utils.native_employee_pilot import NativeEmployeePilot
    from utils.sales_directory import is_sales_office
    l=inherited.checked_factory(entry.LOGIN,str(entry.PG),55432,"postgres")
    ss=inherited.checked_factory(entry.SESSION,str(entry.PG),55432,"postgres")
    directory=inherited.checked_factory(ROLE,str(entry.PG),55432,"postgres")
    entry.verify_role(l,entry.LOGIN,auth["target_db_oid"]);entry.verify_role(ss,entry.SESSION,auth["target_db_oid"]);verify_composed_socket(entry,auth)
    peer=DirectoryPeer(directory,auth["target_db_oid"])
    rows=peer.read_sync()
    need(len({r["key"] for r in rows})==len(rows)
      and {r["key"] for r in rows if r["active"] is True and not is_sales_office(r["name"],r["key"])}==set(preview.read()["names"]))
    backend=NativeEmployeePilot(l,ss);sales_mount=EmployeeSalesMount(preview,EmployeeSalesScope(peer.read))
    app=launch.build(backend,sales_mount=sales_mount)
    AndroidMount(AndroidSession(backend,l,bytes.fromhex(auth["session_secret"])),sales_mount).mount(app)
    management_mount(app)
    app.middlewares.insert(0,guard.middleware(auth["proxy_uid"],global_max=20))
    wanted={("GET","/sales"),("GET","/sales/mobile"),("GET","/api/portal/closed/sales/revenue-preview"),("POST","/api/portal/launch"),("POST","/api/portal/sales/home-preview")}
    wanted|={("GET",p) for p in READS}|{("POST",p) for p in POSTS}
    wanted|={("GET",p) for p in ("/management","/management.css","/management.js","/api/portal/owner/management/status","/api/portal/owner/management/metrics")}
    got=[(r.method,r.resource.canonical) for r in app.router.routes()]
    need(all(got.count(route)==1 for route in wanted) and ("GET","/portal-pilot/sales") not in got and ("POST","/api/portal/sales/{operation}") not in got)
    print("GUEST_HELD_WEB_ASSETS_PRECHECK_OK",flush=True)
    if v.check_only:
        print("GUEST_HELD_WEB_ASSETS_SHADOW_CHECK_OK_NO_SOCKET_NO_PROVIDER",flush=True);return 0
    if v.shadow_http:
        from aiohttp import web
        entry.HTTP=Path("/run/wokker-employee-guest-held-shadow-http-v1/portal.sock")
        app.middlewares.insert(0,web.middleware(anonymous_shadow_only))
    asyncio.run(entry.serve(app,auth["proxy_uid"]));return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:
        print("HOLD_GUEST_HELD_WEB_ASSETS_PRECHECK",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
