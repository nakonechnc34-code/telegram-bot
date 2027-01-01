"""Public source compatibility/parking only. No app, DB, Docker or network."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys

ROOT=Path(__file__).resolve().parents[2]
PORTAL="4aa7e94b119d3fe9bdafcd80822838a56b9d48f3"
PORTAL_STAGE="38c948db987a217212dbea432061dd9a2f980855"
SALES_STAGE="f05801a890dabfc709cbf411eaa329b34d9bf803"
UI="86f9120bff7524c1fc996be3bdb57de34e34e5d0"
ARCHIVE="227291f8b61de73a0f1cd10f67f7c0d0718f45af"
PROFILE="91bd5f0c21343215f4e3d12f1957531e08e708b0"
PUBLISH="ea04d99b0763ed3035c176cc9d97c62e947ebe7f"
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","GIT_NO_LAZY_FETCH":"1"}
PINS={"portal_source":PORTAL,"portal_stage":PORTAL_STAGE,"sales_stage":SALES_STAGE,
      "current_mobile":UI,"archive_reader":ARCHIVE,"read_profile":PROFILE,"publisher_review":PUBLISH}
UNCHANGED=("routes/sales.py","utils/sales_directory.py","utils/sales_restaurant_status.py",
 "utils/operations_roles.py","utils/auth_helpers.py","routes/portal_access.py","utils/portal_policy.py",
 "frontend/sales-mobile.html","frontend/sales-mobile.js","frontend/sales-mobile.css",
 "frontend/portal-module.js","frontend/portal-module.css","deploy/central_entry_off/gate.py")
UI_FILES=("routes/portal_sales.py","frontend/sales-mobile-current.js","frontend/sales-mobile-current.css",
 "deploy/current_sales_private/contract.py","deploy/current_sales_private/route.py","deploy/current_sales_private/mobile.py",
 "deploy/current_sales_private/MOBILE_UI_OFF.md","deploy/current_sales_private/projection.sql",
 "deploy/central_entry_off/gate.py","deploy/sales_history_pilot_off/policy.py")
ARCHIVE_FILES=("deploy/sales_archive_private/common.py","deploy/sales_archive_private/projection.py",
 "deploy/sales_archive_private/projection.sql","deploy/sales_archive_private/revoke_writer.sql")


def need(ok):
    if not ok:raise ValueError("HOLD")


def git(*a):
    return sp.check_output(["git","-c","safe.directory="+str(ROOT),"-C",str(ROOT),*a],env=ENV,timeout=30)


def show(ref,path):return git("show",ref+":"+path)


def digest(raw):return sha256(raw).hexdigest()


def canonical(v):return (json.dumps(v,sort_keys=True,separators=(",",":"))+"\n").encode()


def publisher_schema():
    # Identical narrowly reviewed transformation already used in #1003/#1007
    # fixture. Original #982 still holds; never install this review SQL here.
    sql=show(PUBLISH,"deploy/iiko_publish_off/publish.sql").decode()
    need(sql.count("restaurant text")==5 and "restaurant text COLLATE" not in sql)
    return sql.replace("restaurant text","restaurant text COLLATE \"C\"").encode()


def payload(rev):
    need(re.fullmatch(r"[a-f0-9]{40}",rev) and git("rev-parse","HEAD").decode().strip()==rev
         and not git("status","--porcelain","--untracked-files=no").strip())
    for ref in PINS.values():need(git("cat-file","-t",ref).strip()==b"commit")
    need(("APP_SOURCE=\""+PORTAL+"\"").encode() in show(PORTAL_STAGE,"deploy/portal_staging_off/stage.py"))
    need(git("rev-parse",PORTAL+":routes/portal_sales.py").strip()==b"05dd42fbcb0f95c3ecf724013a56cec75b2ec208")
    for p in UNCHANGED:need(show(PORTAL,p)==show(UI,p))
    for p in ("routes/portal_session.py","utils/native_owner_pilot.py","db.py"):
        need(show(PORTAL,p)==show(PORTAL_STAGE,p))
    for p in UI_FILES:need(show(SALES_STAGE,p)==show(UI,p))
    for p in ARCHIVE_FILES:need(show(SALES_STAGE,p)==show(ARCHIVE,p))
    out={"overlay/"+p:show(UI,p) for p in UI_FILES}
    for p in ("utils/modular_iiko_kernel.py","utils/modular_sales_kernel.py"):
        out["overlay/"+p]=show(PROFILE,p)
    for p in ("deploy/sales_gateway_off/directory.py","deploy/sales_gateway_off/gateway.py"):
        out["overlay/"+p]=show(rev,p)
    out["review/kernel.sql"]=show(PROFILE,"tests/fixtures/modular_iiko_kernel_pg17.sql")
    out["review/publisher-collation.sql"]=publisher_schema()
    out["review/config.json"]=canonical({
        "format":"SALES_GATEWAY_LINK_OFF_V1","mode":"OFF_NO_RUNTIME",
        "portal_uid":10003,"portal_gid":11003,"shared_ipc_gid":11002,"current_reader_uid":10002,
        "current_socket":"/reader/current.sock","current_request":"/api/portal/closed/sales-current",
        "native_mobile":"/sales/mobile","directory_role":"wokker_sales_gateway_directory_reader",
        "directory_authority":"SYNTHETIC_PROOF_ONLY_ACTUAL_HOLD",
        "archive":"STAGED_OFF_NO_IPC_NO_CURRENT_FALLBACK","source":"SYNTHETIC_ONLY_ACTUAL_PUBLICATION_HOLD",
        "central_auth":"EXACT_NATIVE_OWNER_1009_NO_AUTH_CHANGES",
        "full_portal":"HOLD_NO_LEGACY_ROUTE_MIX","pins":PINS})
    return out


def private(p):
    p=Path(p);st=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(st.st_mode)
         and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700)
    return p


def isolated():
    need(os.getuid()==os.geteuid()==0 and sys.flags.isolated
         and {l.split(":")[0].strip() for l in Path("/proc/net/dev").read_text().splitlines()[2:]}=={"lo"}
         and os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"))


def manifest(rev,data):
    return canonical({"format":"SALES_GATEWAY_LINK_OFF_V1","revision":rev,"pins":PINS,
                      "files":{name:{"sha256":digest(raw),"size":len(raw)} for name,raw in data.items()}})


def park(rev,dst):
    isolated()
    dst=Path(dst);need(dst.is_absolute() and dst.resolve()==dst and not dst.exists())
    private(dst.parent);os.umask(0o077)
    data=payload(rev);dst.mkdir(mode=0o700)
    for name,raw in data.items():
        p=dst/name;p.parent.mkdir(parents=True,exist_ok=True)
        with p.open("xb") as w:w.write(raw)
    raw=manifest(rev,data)
    with (dst/"manifest.json").open("xb") as w:w.write(raw)
    print("SALES_GATEWAY_SOURCE_PARKED_OFF",digest(raw))


def check(rev,dst,pin):
    isolated();dst=private(dst);data=payload(rev);data["manifest.json"]=manifest(rev,data)
    need(re.fullmatch(r"[a-f0-9]{64}",pin) and digest(data["manifest.json"])==pin)
    actual=set()
    for p in dst.rglob("*"):
        st=p.lstat()
        need(not p.is_symlink() and st.st_uid==0)
        if p.is_dir():need(stat.S_IMODE(st.st_mode)==0o700)
        else:
            name=p.relative_to(dst).as_posix()
            need(name in data and stat.S_ISREG(st.st_mode) and st.st_nlink==1
                 and stat.S_IMODE(st.st_mode)==0o600 and st.st_size==len(data[name])
                 and p.read_bytes()==data[name])
            actual.add(name)
    need(actual==set(data))
    print("SALES_GATEWAY_SOURCE_CHECKED_OFF")


def main():
    if len(sys.argv)==1:print("SALES_GATEWAY_OFF_NO_ACTION");return
    if len(sys.argv)==4 and sys.argv[1]=="--park":park(sys.argv[2],sys.argv[3])
    elif len(sys.argv)==5 and sys.argv[1]=="--check":check(sys.argv[2],sys.argv[3],sys.argv[4])
    else:raise ValueError("HOLD")


if __name__=="__main__":
    try:main()
    except Exception:print("SALES_GATEWAY_HOLD");raise SystemExit(78) from None
