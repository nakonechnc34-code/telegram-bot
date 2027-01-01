"""OFF portal-only trusted native RealDictRow fix over exact live full Sales sidecar.
Preserve native employee HMAC/session, guest assets and Android preview. No
provider, writes, legacy standalone login or raw current generation mount.
"""
import argparse,asyncio,hashlib,json,os,re,sys,traceback,signal,stat
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path("/app/deploy/closed_portal_owner_off")
UID=19002
GUEST_SHA="279a6437fa998a3331f90e30cb2ed93ed05c8f4198a6a02855c3b4695230f3a3"
FULL_SOURCE_HEAD="0bd629cebc0eeadfa0b6f9b5d3e8e60d74144d7e"
HISTORY_SHA="6494733ac15bfdf4a2d53b64e2bf592dcad0d8eeab4ad71164ecf94f275c0a2b"
PORTAL_CODE=Path("/run/sales-full-portal-code")
WORKER_BLOBS={"legacy_reader.py":"a727d0fc09dc79738fed6d8f473bea455f40fc87","native_gateway.py":"45ff87451c17fef62c92385db1be6372ed14f7b3","current_source.py":"cf109044f0102de761fe3f60a06eaf79fa0d0ad7"}
FULL_PINS={"/run/full_sales_portal_mount.py":"04ec24b07c86f5c0ef05cfe2ea07cd9dcce4d877551b9e54b9612b400bad51ec","/run/full_sales_launcher.py":"db58947c538298b0aaaa1e3dacd43a78805b5a88f1217902a6602bb6d9869282","/app/deploy/closed_portal_owner_off/sales_original_frontend.py":"821265fa6ca1b88ab8a2cd8b274b757520ee9a1fd6ed6bc4c0e14b501ebee84f","/app/deploy/closed_portal_owner_off/sales_original_readonly_guard.js":"d11776479c44179738a5c4879f138dbc56617d56c3c2f91ce3210b6f4ffabc5d"}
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
def parse_full(raw,key):
    q=json.loads(raw,object_pairs_hook=pairs)
    need(type(q)is dict and set(q)=={"format","source_head","runtime_receipt_sha256","historical_boundary_sha256","history_authority","current_source_mode","peer_key_sha256","reader_uid","reader_gid","portal_uid","socket","provider_calls","business_writes","publication_allowed"}
      and q["format"]=="WOKKER_SALES_FULL_PORTAL_PEER_OFF_V1" and q["source_head"]==FULL_SOURCE_HEAD and pin(q["runtime_receipt_sha256"])
      and q["historical_boundary_sha256"]==HISTORY_SHA and q["history_authority"]=="LOCAL_RESTORED_PRIOR_REPORT_ONLY" and q["current_source_mode"] in ("OFF","IMMUTABLE_POINTER_V1")
      and len(key)==32 and q["peer_key_sha256"]==sha(key) and q["reader_uid"]==10008 and q["reader_gid"]==11008 and q["portal_uid"]==UID and q["socket"]=="/run/wokker-sales-full-reader/reader.sock"
      and q["provider_calls"] is q["business_writes"] is q["publication_allowed"] is False)
    p=Path(q["socket"]);d=p.parent.lstat();s=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(d.st_mode) and d.st_uid==10008 and d.st_gid==UID and stat.S_IMODE(d.st_mode)==0o2750
      and stat.S_ISSOCK(s.st_mode) and s.st_uid==10008 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o660)
    return q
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
def main():
    a=argparse.ArgumentParser();a.add_argument("--receipt",required=True);a.add_argument("--sales-receipt",required=True);a.add_argument("--ui-receipt",required=True);a.add_argument("--android-receipt",required=True);a.add_argument("--guest-assets-receipt",required=True);a.add_argument("--full-peer-receipt",required=True);a.add_argument("--check-only",action="store_true");a.add_argument("--shadow-http",action="store_true");a.add_argument("--sidecar-http",action="store_true");v=a.parse_args()
    need(sum((v.check_only,v.shadow_http,v.sidecar_http))<=1 and (v.sidecar_http or v.shadow_http or v.check_only))
    if v.check_only:signal.alarm(40)
    if v.shadow_http:signal.alarm(80)
    need(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID and set(os.getgroups())<={UID})
    sys.path[:0]=[str(ROOT),"/run",str(PORTAL_CODE)]
    import public_employee_guest_held_runtime as guest
    need(sha(Path(guest.__file__).read_bytes())==GUEST_SHA)
    for path,expected in FULL_PINS.items():need(sha(Path(path).read_bytes())==expected)
    for name,expected in WORKER_BLOBS.items():
        raw=(PORTAL_CODE/name).read_bytes();need(hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==expected)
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
    guest.parse_guest(entry.read_receipt(v.guest_assets_receipt),android_raw,False)
    full_path=Path(v.full_peer_receipt);full_key=entry.read_receipt(full_path.parent/"peer.key");fullraw=entry.read_receipt(full_path);full=parse_full(fullraw,full_key)
    hot=json.loads(entry.read_receipt(PORTAL_CODE/"gateway-hotfix.json"),object_pairs_hook=pairs)
    need(type(hot)is dict and set(hot)=={"format","scope","peer_receipt_sha256","worker_runtime_receipt_sha256","old_gateway_blob","new_gateway_blob","approval_reference","worker_code_changed","provider_calls","business_writes","session_revoke"}
      and hot["format"]=="WOKKER_SALES_PORTAL_GATEWAY_REALDICTROW_HOTFIX_V1" and hot["scope"]=="TRUSTED_NATIVE_REALDICTROW_AND_IMMUTABLE_PUBLIC_ASSETS_ONLY"
      and hot["peer_receipt_sha256"]==sha(fullraw) and hot["worker_runtime_receipt_sha256"]==full["runtime_receipt_sha256"]
      and hot["old_gateway_blob"]=="01b0f85bc14f94cb9d8e1e5ca59ce15861adef6c" and hot["new_gateway_blob"]==WORKER_BLOBS["native_gateway.py"]
      and type(hot["approval_reference"])is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",hot["approval_reference"]) and hot["worker_code_changed"] is hot["provider_calls"] is hot["business_writes"] is hot["session_revoke"] is False)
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
    from native_gateway import Client,NativeMount
    from full_sales_portal_mount import FullSalesPortalMount,READS as FULL_READS,POSTS as FULL_POSTS
    import full_sales_launcher
    native_mount=NativeMount(Client(Path(full["socket"]),full_key,full["reader_uid"]),peer.read,history_authority=full["history_authority"],current_source_enabled=full["current_source_mode"]=="IMMUTABLE_POINTER_V1")
    app=full_sales_launcher.build(backend,FullSalesPortalMount(native_mount,sales_mount))
    AndroidMount(AndroidSession(backend,l,bytes.fromhex(auth["session_secret"])),sales_mount).mount(app)
    app.middlewares.insert(0,guard.middleware(auth["proxy_uid"],global_max=20))
    wanted={("GET",p) for p in FULL_READS}|{("POST",p) for p in FULL_POSTS}|{("GET",p) for p in READS}|{("POST",p) for p in POSTS}
    got=[(r.method,r.resource.canonical) for r in app.router.routes()]
    need(all(got.count(route)==1 for route in wanted) and ("GET","/portal-pilot/sales") not in got and ("POST","/api/portal/sales/{operation}") not in got)
    print("FULL_SALES_NATIVE_WEB_PRECHECK_OK",flush=True)
    if v.check_only:
        print("FULL_SALES_NATIVE_WEB_SHADOW_CHECK_OK_NO_SOCKET_NO_PROVIDER",flush=True);return 0
    if v.shadow_http:
        from aiohttp import web
        entry.HTTP=Path("/run/wokker-employee-full-sales-shadow-http-v1/portal.sock")
        app.middlewares.insert(0,web.middleware(guest.anonymous_shadow_only))
    if v.sidecar_http:
        from aiohttp import web
        entry.HTTP=Path("/run/wokker-sales-full-web/portal.sock")
        raw=Path("/run/sales_full_sidecar_paths.py").read_bytes();need(hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()=="9f13e238218b869047002ef033a7c436684a670c")
        from sales_full_sidecar_paths import allowed
        @web.middleware
        async def sales_only(request,handler):
            if (request.method,request.path) not in allowed():return web.Response(status=404,headers={"Cache-Control":"no-store"})
            return await handler(request)
        app.middlewares.insert(0,sales_only)
    asyncio.run(entry.serve(app,auth["proxy_uid"]));return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:
        print("HOLD_FULL_SALES_NATIVE_WEB_PRECHECK",type(e).__name__,">".join(Path(f.filename).name+":"+str(f.lineno) for f in traceback.extract_tb(e.__traceback__)),flush=True);raise SystemExit(78) from None
