"""Read-only receipt/image review. Never constructs or starts a gateway/runtime."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys
import tarfile
import io

PORTAL="38c948db987a217212dbea432061dd9a2f980855"
APP="4aa7e94b119d3fe9bdafcd80822838a56b9d48f3"
SALES="f05801a890dabfc709cbf411eaa329b34d9bf803"
CURRENT="86f9120bff7524c1fc996be3bdb57de34e34e5d0"
ARCHIVE="227291f8b61de73a0f1cd10f67f7c0d0718f45af"
PROFILE="91bd5f0c21343215f4e3d12f1957531e08e708b0"
LEGACY="60b65f76b4568f2344edcb8b982a6561c6f928de"
MODULE_AUTH="c38418a3a908f80a6838cb773ed09adb0ed46704"
MODULE_SHA="af6f10afa0fc6d8e1326a20fb523e0754d78bb8e3d319779083ff77ed7030f03"
MODULE_WHEELS="0e546b0585e32f258f41b96f9b0ea7df88150c1aecdc57dfa328d921be139f38"
NOTIFICATIONS="84067ca56c135da233629f075edf22d6c6b1d5f5"
BASE="sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666"
MANIFEST_SHA="a13838c2f1a321bfc5f45c9fd3134cf511181972e582bd1b68971bc305fe800d"
OPERATOR_SHA="bd2913626d2ed278f40dccb515c733fe004d0b17eac194e942ba7c5550c38bf6"
PORTAL_SOURCE_SHA="d5e4d02a52c758f3c2cbed5c21d5b4d84c7d6be987c34b88a9d1d112c9449bae"
PORTAL_WHEEL_SHA="506349b60b5308991bd68464bae0f05d969ad084239c9400817f287ae5e9bbd5"
SALES_WHEEL_SHA="930e7e58b33a4f9c39e7532d7a40147925cf3372baed4229cbebe0cf3ba9ce6b"
ROLES={"control":"10005:11005","tabell":"10006:11006","orders":"10007:11007"}
PORTAL_TAG="wokker-portal-staged-off:"+PORTAL[:12]
NOTIFICATION_TAG="wokker-notifications-staged-off:"+NOTIFICATIONS[:12]
NOTIFICATION_FILES={"scripts/review_alert_worker.py","scripts/ratings_schedule_worker.py","scripts/stoplists_worker.py","utils/review_alert_runtime.py","utils/ratings_schedule_runtime.py","utils/vendor_review_worker.py","utils/yandex_db.py","routes/yandex_ratings.py"}
HOLD=("REAL_CENTRAL_OWNER_AUTHORITY_AND_SESSION_FACTORIES","PRIVATE_READ_PROJECTION_ROLES_AND_HBA",
      "OWNER_SCOPE_DIGEST_RESOLVER_AND_REAL_UID_HMAC_PEERS","SALES_CURRENT_1007_BINDING_AND_PUBLISHER",
      "SALES_ARCHIVE_1011_SOURCE_PROOF_AND_HTTP_ADAPTER","AUXILIARY_MODULES_AND_WRITES",
      "IIKO_AND_NOTIFICATIONS_PROVIDER_ACTIVATION","TLS_INGRESS_AND_DNS")
ROUTES=(
 ["POST","/api/portal/control/registry","control"],["POST","/api/portal/control/report","control"],
 ["POST","/api/portal/timesheet/restaurants","tabell"],["GET","/api/timesheet/workspace","tabell"],
 *[["POST","/api/portal/orders/"+a,"orders"] for a in ("setup","history","form","territory_queue","summary")])
PEERS={"control":["/ctrl/read.sock",10005],"tabell":["/tabell/read.sock",10006],"orders":["/orders/read.sock",10007],
       "sales_current_HOLD":["/reader/current.sock",10002]}
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null"}

def need(x):
    if not x:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def iid(v):need(type(v)is str and re.fullmatch("sha256:[a-f0-9]{64}",v));return v
def enc(v):return (json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n").encode()
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def canonical(p):p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/") and "," not in str(p));return p
def directory(p):p=canonical(p);s=p.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700);return p
def file(p,max_size,expected=None):
    p=canonical(p);s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode) in (0o400,0o600) and 0<s.st_size<=max_size)
    b=p.read_bytes()
    if expected is not None:need(sha(b)==pin(expected))
    return b
def record(p,external):return decode(file(p,256*1024,external))
def all_off(d,fields):need(all(d[k] is True for k in fields))
def exact_shape(d,fields):need(type(d)is dict and set(d)==set(fields.split()))
def source_receipt(r,manifest):
    exact_shape(r,"version plan_sha256 manifest_sha256 operator_sha256 copied prior_image_presence_not_receipt docker_unchanged actual_container_started actual_db_connected business_provider_calls activation")
    need(r["version"]=="WOKKER_SOURCE_ONLY_OFF" and r["manifest_sha256"]==MANIFEST_SHA and r["operator_sha256"]==OPERATOR_SHA
         and r["docker_unchanged"] is True and r["actual_container_started"] is r["actual_db_connected"] is r["business_provider_calls"] is False
         and r["activation"]=="HOLD" and pin(r["plan_sha256"]))
    want=[dict(component=c["name"],pr=s["pr"],commit=s["commit"],**f) for c in manifest["components"] for s in c["sources"] for f in s["files"]]
    need(len(want)==56 and want==r["copied"] and len({(x["component"],x["commit"],x["path"]) for x in want})==56)
    return want
def portal_receipt(r):
    exact_shape(r,"format recipe_revision app_source source_receipt_sha256 wheel_review_sha256 base_config_id local_config_id tag compose_sha256 no_runtime_started no_database_access no_external_calls no_public_ingress")
    need(r["format"]=="PORTAL_IMAGE_BUILT_OFF_NOT_STARTED" and r["recipe_revision"]==PORTAL and r["app_source"]==APP
         and r["source_receipt_sha256"]==PORTAL_SOURCE_SHA and r["wheel_review_sha256"]==PORTAL_WHEEL_SHA and r["base_config_id"]==BASE and r["tag"]==PORTAL_TAG)
    all_off(r,("no_runtime_started","no_database_access","no_external_calls","no_public_ingress"));pin(r["compose_sha256"]);iid(r["local_config_id"])
def sales_receipt(r):
    exact_shape(r,"format mode build current_profile historical_scope_contract mobile_ui legacy_fixture base wheel_sha256 source_pack_sha256 profile_pack_sha256 images")
    need(r["format"]=="SALES_STAGE_OFF_V1" and r["mode"]=="OFF_NO_START" and r["build"]==SALES and r["current_profile"]==PROFILE
         and r["historical_scope_contract"]==ARCHIVE and r["mobile_ui"]==CURRENT and r["legacy_fixture"]==LEGACY
         and r["base"]==BASE and r["wheel_sha256"]==SALES_WHEEL_SHA and set(r["images"])=={"current","archive"})
    pin(r["source_pack_sha256"]);pin(r["profile_pack_sha256"])
    for k,v in r["images"].items():
        exact_shape(v,"tag id bytes");need(v["tag"]=="wokker-sales-stage-off/"+k+":"+SALES and iid(v["id"]) and type(v["bytes"])is int and 0<v["bytes"]<512*1024**2)
def modules_receipt(r):
    exact_shape(r,"status source_sha256 wheel_sha256 auth_revision images project_containers database_access ingress rights_changed project_started")
    need(r["status"]=="THREE_READ_IMAGES_STAGED_OFF" and r["source_sha256"]==MODULE_SHA and r["wheel_sha256"]==MODULE_WHEELS and r["auth_revision"]==MODULE_AUTH
         and type(r["project_containers"])is int and r["project_containers"]==0 and r["database_access"] is r["ingress"] is r["rights_changed"] is r["project_started"] is False
         and set(r["images"])=={"deps",*ROLES})
    for i in r["images"].values():iid(i)
def notification_receipt(r,portal,portal_pin,source_rows):
    exact_shape(r,"format tag local_config_id app_source overlay_source portal_receipt_sha256 portal_local_config_id files_sha256 no_runtime_started no_database_access no_external_calls no_public_ingress")
    expected={f["path"]:f["sha256"] for f in source_rows if f["commit"]==NOTIFICATIONS and f["path"] in NOTIFICATION_FILES}
    need(set(expected)==NOTIFICATION_FILES and r["files_sha256"]==expected and r["format"]=="NOTIFICATIONS_IMAGE_BUILT_OFF_NOT_STARTED"
         and r["tag"]==NOTIFICATION_TAG and r["app_source"]==APP and r["overlay_source"]==NOTIFICATIONS and r["portal_receipt_sha256"]==portal_pin
         and r["portal_local_config_id"]==portal["local_config_id"] and iid(r["local_config_id"]))
    all_off(r,("no_runtime_started","no_database_access","no_external_calls","no_public_ingress"))
def review_files(root,pins):
    root=directory(root);need(len(pins)==5)
    source,portal,sales,modules,notifications=[pin(x) for x in pins]
    manifest=decode(file(root/"manifest.json",128*1024,MANIFEST_SHA))
    rows=source_receipt(record(root/"receipt.json",source),manifest)
    need(not (root/"HOLD").exists())
    for row in rows:
        b=file(root/row["component"]/row["commit"]/row["path"],4*1024*1024,row["sha256"]);need(len(b)==row["bytes"])
    p=record(root/"build-portal/build-receipt.json",portal);portal_receipt(p)
    s=record(root/"build-sales/receipt.json",sales);sales_receipt(s)
    m=record(root/"build-module-read-images/receipt.json",modules);modules_receipt(m)
    n=record(root/"notifications-image-1022/build-receipt.json",notifications);notification_receipt(n,p,portal,rows)
    src=decode(file(root/"portal-source/source-receipt.json",128*1024,PORTAL_SOURCE_SHA))
    need(src["format"]=="PORTAL_STAGED_SOURCE_ONLY_OFF" and src["recipe_revision"]==PORTAL and src["app_source"]==APP)
    for name in ("app/app.py","app/routes/portal_session.py","app/routes/portal_launch.py","app/routes/portal_original.py","app/routes/portal_control.py","app/routes/portal_timesheet.py","app/routes/timesheet.py","app/routes/portal_orders.py","app/routes/procurement.py","app/routes/portal_sales.py","app/utils/native_owner_pilot.py","guard.py","Dockerfile"):
        file(root/"portal-source"/name,2*1024*1024,src["files"][name])
    compose=decode(file(root/"build-portal/compose.json",65536,p["compose_sha256"]))
    cfg=compose["services"]["portal"]
    need(set(compose["services"])=={"portal"} and cfg["image"]==PORTAL_TAG and cfg["network_mode"]=="none" and cfg["profiles"]==["closed-off"] and cfg["command"]==["--off"]
         and cfg["read_only"] is True and cfg["restart"]=="no" and not any(cfg.get(k) for k in ("ports","volumes","environment","env_file","build")))
    # Public Sales source packs; no archive business workbook or data files.
    raw=file(root/"build-sales/sales-source.tar",32*1024*1024,s["source_pack_sha256"])
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:") as t:
        names={e.name for e in t if e.isfile()};need({"routes/portal_sales.py","deploy/current_sales_private/route.py","deploy/current_sales_private/mobile.py","deploy/sales_archive_private/projection.py"}<=names)
    file(root/"build-sales/read-contract-source.tar",2*1024*1024,s["profile_pack_sha256"])
    ids=[p["local_config_id"],n["local_config_id"],*[a["id"] for a in s["images"].values()],*m["images"].values()]
    need(len(ids)==len(set(ids))==8)
    return p,s,m,n
def image_specs(p,s,m,n):
    out={PORTAL_TAG:(p["local_config_id"],"10003:11003",["python","-I","-B","/opt/portal-off/guard.py"],["--off"],{"org.wokker.mode":"OFF_BUILD_ONLY","org.wokker.recipe":PORTAL,"org.wokker.app-source":APP,"org.wokker.source-receipt":PORTAL_SOURCE_SHA,"org.wokker.wheel-review":PORTAL_WHEEL_SHA}),
         NOTIFICATION_TAG:(n["local_config_id"],"10003:11003",["python","-I","-B","/opt/notifications-off/guard.py"],["--off"],{"org.wokker.notifications-mode":"OFF_BUILD_ONLY","org.wokker.notifications-source":NOTIFICATIONS,"org.wokker.notifications-base":p["local_config_id"],"org.wokker.recipe":PORTAL,"org.wokker.app-source":APP,"org.wokker.wheel-review":PORTAL_WHEEL_SHA})}
    for k,v in s["images"].items():
        impl="from deploy.current_sales_private.reader import main" if k=="current" else "from deploy.sales_archive_private.projection import main"
        out[v["tag"]]=(v["id"],"10002:11002",["python","-I","-B","-c","import sys;sys.path.insert(0,'/lab');"+impl+";raise SystemExit(main())"],None,
                       {"wokker.sales.stage":"OFF","wokker.sales.role":k,"org.opencontainers.image.revision":SALES})
    for k,v in m["images"].items():
        out["wokker-module-read-staged-off:971-"+MODULE_SHA[:12]+"-"+k]=(v,ROLES.get(k),
               ["python","-I","-B","/opt/reader-off/guard.py"] if k in ROLES else None,["--off"] if k in ROLES else None,
               {"wokker.stage.off":k,"wokker.source.sha256":MODULE_SHA,"wokker.source.off":MODULE_AUTH})
    return out
def image_check(tag,spec,row):
    want,user,entry,cmd,labels=spec;c=row["Config"]
    need(row["Id"]==want and tag in row["RepoTags"] and row["Os"]=="linux" and row["Architecture"]=="amd64"
         and all(c["Labels"].get(k)==v for k,v in labels.items()) and not c.get("ExposedPorts") and not c.get("Volumes"))
    if user is not None:need(c["User"]==user and c["Entrypoint"]==entry and (c.get("Cmd")==cmd or cmd is None and c.get("Cmd") in ([],None)))
    if tag==NOTIFICATION_TAG:
        env=dict(v.split("=",1) for v in c["Env"])
        for k,v in {"WOKKER_VENDOR_WORKER_MODE":"off","WOKKER_VENDOR_PERIODIC_AUTO_PREPARE":"0","WOKKER_REVIEW_ALERT_WORKER_MODE":"off","WOKKER_VENDOR_REVIEW_WORKER":"0","WOKKER_RATINGS_SCHEDULE_WORKER_MODE":"off","WOKKER_YANDEX_RATINGS_WORKER":"0","WOKKER_STOPLIST_WORKER_MODE":"off"}.items():need(env.get(k)==v)
def docker(cli,*args):
    return sp.check_output(["docker","--config",str(cli),"--host=unix:///var/run/docker.sock",*args],env=ENV,stdin=sp.DEVNULL,stderr=sp.DEVNULL,timeout=30)
def review(root,pins):
    root=directory(root);p,s,m,n=review_files(root,pins);cli=directory(root/"build-portal/cli")
    need(docker(cli,"ps","-aq").strip()==b"")
    for tag,spec in image_specs(p,s,m,n).items():
        row,=decode(docker(cli,"image","inspect",tag));image_check(tag,spec,row)
    need(docker(cli,"ps","-aq").strip()==b"")
    plan=dict(format="CLOSED_GATEWAY_REVIEW_ONLY_HOLD",receipt_pins=list(pins),routes=ROUTES,peer_contract=PEERS,
        owner_authority="HOLD",real_peer_bindings="HOLD",sales_current="HOLD",historical_http="HOLD",holds=list(HOLD),activation_authorized=False)
    print("GATEWAY_7_OFF_IMAGES_PLUS_DEPS_RECEIPTS_MATCH_NO_CONTAINERS_NO_DB",flush=True)
    print("GATEWAY_REVIEW_ONLY_PLAN_SHA256 "+sha(enc(plan)),flush=True)
    print("GATEWAY_ACTIVATION_HOLD_"+"_".join(("OWNER_AUTHORITY","PRIVATE_BINDINGS","SALES","PROVIDERS","INGRESS")),flush=True)
if __name__=="__main__":
    try:
        need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST")
             and len(sys.argv)==8 and sys.argv[1]=="--review")
        review(sys.argv[2],sys.argv[3:])
    except BaseException:print("GATEWAY_RECEIPT_REVIEW_HOLD_NO_START",flush=True);raise SystemExit(78) from None
