"""Separate employee Sales public preview candidate. Actual activation HOLD.

Reuse exact native employee auth/secret/session store and Caddy kernel peer.
New protected Sales receipt/role/source and explicit separate approval.
"""
import argparse,asyncio,hashlib,json,os,re,sys
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path("/app/deploy/closed_portal_owner_off")
UID=19002
ENTRY_SHA="a357cc3e42877798a7d1c04f494b5974034e81354440facce935c3ecaa0e2314"
CADDY_SHA="ad0464b63ba8066f8d10d6764c67f72ace41e1f9b21523afe93587e091f8f52e"
PINS={
 "deploy/closed_portal_owner_off/private_employee_launcher.py": "e694efe547013d5366020cc187c5fb65c34be8dcd58eb163f26eb492b4017529",
 "deploy/closed_portal_owner_off/employee_sales_scope.py": "8677207b81ee583fca8f3a4769161c9d3a9a143314a208ea28afdb3e4976fc8e",
 "deploy/closed_portal_owner_off/employee_sales_mount.py": "9f2df61f2e90342a05f8f7640818374522a693113801a6c6688a20f821a6550c",
 "deploy/closed_portal_owner_off/employee_sales_directory.py": "213a46f81dd08c41b704374fcfd3f648038d86ca8278e2b7f218fb990902aae0",
 "deploy/closed_portal_owner_off/sales_private_mount.py": "8b472957a9aa5a0e0515e03e9d186b73be18874cd98111a4c08b7765bc34e5ee"
}
KEYS=set("format mode runtime_uid runtime_gid auth_entry_receipt_sha256 directory_peer_receipt_sha256 preview_path preview_sha256 transfer_receipt_sha256 public_approval_pin caddy_config_sha256 runtime_source_sha256 created_at expires_at public_ingress sales_public metrics_qualified business_writes historical_peer_enabled".split())
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def pairs(xs):
    d=dict(xs);need(len(d)==len(xs));return d
def stamp(s):d=datetime.fromisoformat(s);need(d.utcoffset()==timedelta(0));return d
def parse(raw,auth_raw,auth,auth_end,now):
    s=json.loads(raw,object_pairs_hook=pairs)
    need(type(s)is dict and set(s)==KEYS and s["format"]=="WOKKER_EMPLOYEE_SALES_PUBLIC_PREVIEW_V1"
      and s["mode"]=="EXISTING_NATIVE_EMPLOYEE_SCOPED_REVENUE_ONLY" and s["runtime_uid"]==s["runtime_gid"]==UID
      and s["auth_entry_receipt_sha256"]==sha(auth_raw)
      and all(pin(s[k]) for k in ("directory_peer_receipt_sha256","preview_sha256","transfer_receipt_sha256","public_approval_pin"))
      and s["public_approval_pin"]!=auth["public_approval_pin"]
      and s["runtime_source_sha256"]==sha(Path(__file__).read_bytes()) and s["caddy_config_sha256"]==CADDY_SHA
      and s["public_ingress"] is s["sales_public"] is True
      and s["metrics_qualified"] is s["business_writes"] is s["historical_peer_enabled"] is False
      and s["preview_path"]=="/mnt/wokker-db-secure/sales-employee-preview-v1/preview.json")
    start,end=stamp(s["created_at"]),stamp(s["expires_at"])
    need(start<=now<end<=start+timedelta(minutes=20) and end<=auth_end)
    return s,end
def main():
    a=argparse.ArgumentParser();a.add_argument("--receipt",required=True);a.add_argument("--sales-receipt",required=True);v=a.parse_args()
    need(os.getuid()==os.geteuid()==os.getgid()==os.getegid()==UID and set(os.getgroups())<={UID})
    sys.path[:0]=[str(ROOT),"/run"]
    import public_employee_runtime as entry
    need(sha(Path(entry.__file__).read_bytes())==ENTRY_SHA and sha(entry.GUARD.read_bytes())==entry.GUARD_SHA)
    for path,expected in entry.FILES.items():
        if path in PINS:continue
        raw=(Path("/app")/path).read_bytes();need(hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==expected)
    for path,expected in PINS.items():need(sha((Path("/app")/path).read_bytes())==expected)
    import private_employee_launcher as launch
    import launcher as inherited
    import public_proxy_guard_off as guard
    from sales_private_mount import BoundPreview
    from employee_sales_scope import EmployeeSalesScope
    from employee_sales_mount import EmployeeSalesMount
    from employee_sales_directory import DirectoryPeer,ROLE
    auth_raw=entry.read_receipt(v.receipt);auth,auth_end=entry.parse(auth_raw)
    s,end=parse(entry.read_receipt(v.sales_receipt),auth_raw,auth,auth_end,datetime.now(timezone.utc))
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
    print("PUBLIC_EMPLOYEE_SALES_SCOPED_REVENUE_ONLY_PRECHECK_OK",flush=True)
    asyncio.run(entry.serve(app,auth["proxy_uid"],end));return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:print("HOLD_PUBLIC_EMPLOYEE_SALES_PRECHECK");raise SystemExit(78) from None
