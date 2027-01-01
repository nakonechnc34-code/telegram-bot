#!/usr/bin/env python3
"""WOKKER management OFF: local root-only, exact operator allowlist.
No public command endpoint. Never invokes a shell, Docker daemon API, a core
stop/start, a provider, a database or a generic package build.
"""
import argparse,fcntl,hashlib,json,os,re,ssl,stat,subprocess,sys,time,urllib.request
from datetime import datetime,timezone
from pathlib import Path
BASE=Path("/mnt/wokker-db-secure/wokker-management-off-v1")
REPO="nakonechnc34-code/telegram-bot"
PREFIX="deploy/sales_full_read_off/"
RELEASES={
 "sales-static-assets-v1":{
  "module":"sales","commit":"458f13998280c7ce5fb546f688304d17d459ca89","pr":1170,
  "ci":{"53203141479":"browser","53203141510":"pg17"},
  "operator":"sales_static_assets_hotfix_off.py",
  "files":{
   "native_gateway_public_assets.py":"848c6dff991cdef56d305c6d2328fbbe93664f87df7a53faf74cbbca78ead901",
   "public_employee_full_sales_sidecar_static_assets_runtime.py":"6e2f971f999d465923a6db9765205871dfc5e52b8a50fdc548203ad45c6dde7a",
   "sales_static_assets_hotfix_off.py":"c8c46c3b4cac4d3d00e863314e9f5a14370a4f2c2ae806d7cf4bc509de5e19e2"},
  "review_marker":"SALES_STATIC_ASSETS_HOTFIX_REVIEW_OK_NO_CHANGES",
  "apply_marker":"SALES_STATIC_ASSETS_HOTFIX_HTTPS_READY_PRIMARY_WORKER_PRESERVED",
  "rollback_marker":"SALES_STATIC_ASSETS_HOTFIX_ROLLBACK_OLD_SIDECAR_READY_PRIMARY_WORKER_PRESERVED",
  "stage_kind":"SOURCE_ONLY_EXISTING_IMAGE","provider_calls":False,"core_restart":False,
 }}
UNITS={"portal":"wokker-employee-entry.service","sales_web":"wokker-sales-full-web.service",
 "sales_reader":"wokker-sales-full-reader-supervisor.service","core":"wokker-core-persistent-standing.service"}
ACTIVE={"active","inactive","activating","deactivating","failed","reloading","maintenance"}
SUB={"running","dead","failed","start","stop","exited","auto-restart","reload","start-pre","stop-sigterm","stop-post","stop-sigkill"}
RESULT={"success","exit-code","signal","timeout","core-dump","watchdog","resources","protocol","start-limit-hit","oom-kill"}
MARKERS={
 "core":("CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE","PRIVATE_COMBINED_METRICS_STAGED","WAIT_DURABLE_COOLDOWN","STOP_APPROVED_UPDATE_DRAIN"),
 "sales_web":("SALES_STATIC_ASSETS_HOTFIX_HTTPS_READY_PRIMARY_WORKER_PRESERVED","SALES_STATIC_ASSETS_HOTFIX_ROLLBACK_OLD_SIDECAR_READY_PRIMARY_WORKER_PRESERVED","HOLD_SALES_STATIC_ASSETS_PORTAL_HOTFIX"),
}
STATES={"STAGED","REVIEWED","APPLY_IN_PROGRESS","APPLIED","ROLLED_BACK","HELD","UNCERTAIN"}
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def now():return datetime.now(timezone.utc).isoformat()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None
def pairs(xs):
    d=dict(xs);need(len(d)==len(xs));return d
def dec(b):return json.loads(b,object_pairs_hook=pairs)
def folder(p):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700);return p
def raw(p,max_size=2_000_000,mode=0o600):
    p=Path(p);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==mode and 0<s.st_size<=max_size)
    with p.open("rb") as f:b=f.read(max_size+1)
    need(len(b)==s.st_size);return b
def fsync_dir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def write(p,b,mode=0o600,gid=0):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,mode)
    with os.fdopen(fd,"wb") as f:
        os.fchown(f.fileno(),0,gid);os.fchmod(f.fileno(),mode);f.write(b);f.flush();os.fsync(f.fileno())
    fsync_dir(p.parent)
def atomic(p,b,mode=0o600,gid=0):
    tmp=p.parent/("."+p.name+".next-"+str(os.getpid()))
    write(tmp,b,mode,gid)
    os.replace(tmp,p);fsync_dir(p.parent)
def state(p):return dec(raw(p/"state.json",max_size=10000))
def change(p,key,phase,**extra):
    need(phase in STATES);atomic(p/"state.json",enc(dict(format="WOKKER_DEPLOYMENT_PHASE_V1",release=key,phase=phase,at=now(),**extra)))
def release(key):
    need(key in RELEASES);return RELEASES[key]
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def https(url,limit=2_000_000):
    # All callers construct fixed public GitHub URLs from the compiled manifest.
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    req=urllib.request.Request(url,headers={"User-Agent":"WOKKER-Deployment-ReadOnly/1","Accept":"application/json" if "api.github.com" in url else "application/octet-stream"})
    with opener.open(req,timeout=20) as res:
        need(res.status==200 and res.geturl()==url);b=res.read(limit+1);need(0<len(b)<=limit);return b
def ci_verify(r,fetch=https):
    api="https://api.github.com/repos/"+REPO
    pr=dec(fetch(api+"/pulls/"+str(r["pr"])))
    need(pr["number"]==r["pr"] and pr["head"]["sha"]==r["commit"] and pr["head"]["repo"]["full_name"]==REPO)
    jobs=[]
    for run_id,names in r["ci"].items():
        run=dec(fetch(api+"/actions/runs/"+run_id));need(str(run["id"])==run_id and run["head_sha"]==r["commit"] and run["event"]=="pull_request" and run["status"]=="completed" and run["conclusion"]=="success")
        alljobs=dec(fetch(api+"/actions/runs/"+run_id+"/jobs"))
        names=[names] if type(names)is str else names
        for name in names:
            match=[j for j in alljobs["jobs"] if j["name"]==name]
            need(len(match)==1 and match[0]["status"]=="completed" and match[0]["conclusion"]=="success" and str(match[0]["run_id"])==run_id)
            jobs.append(dict(run_id=run_id,job_id=str(match[0]["id"]),name=name,conclusion="success"))
    return dict(format="WOKKER_EXACT_PUBLIC_CI_V1",repo=REPO,pr=r["pr"],commit=r["commit"],jobs=jobs,verified_at=now())
def check_ci(r,q):
    need(type(q)is dict and set(q)=={"format","repo","pr","commit","jobs","verified_at"} and q["format"]=="WOKKER_EXACT_PUBLIC_CI_V1" and q["repo"]==REPO and q["pr"]==r["pr"] and q["commit"]==r["commit"])
    need(type(q["jobs"])is list and len(q["jobs"])==len(r["ci"]) and all(type(j)is dict and set(j)=={"run_id","job_id","name","conclusion"} and j["run_id"] in r["ci"] and j["name"]==r["ci"][j["run_id"]] and j["conclusion"]=="success" and j["job_id"].isdigit() for j in q["jobs"]))
    need({j["run_id"] for j in q["jobs"]}==set(r["ci"]))
def verify_stage(p,r):
    folder(p);folder(p/"source");need({v.name for v in (p/"source").iterdir()}==set(r["files"])-{r["operator"]})
    for n,h in r["files"].items():need(sha(raw((p if n==r["operator"] else p/"source")/n))==h)
    check_ci(r,dec(raw(p/"ci.json",10000)))
def prepare(key,fetch=https):
    r=release(key);p=BASE/key;need(not p.exists());ci=ci_verify(r,fetch)
    blobs={}
    for n,h in r["files"].items():
        b=fetch("https://raw.githubusercontent.com/"+REPO+"/"+r["commit"]+"/"+PREFIX+n);need(sha(b)==h);blobs[n]=b
    p.mkdir(mode=0o700);(p/"source").mkdir(mode=0o700);fsync_dir(BASE)
    for n,b in blobs.items():write((p if n==r["operator"] else p/"source")/n,b)
    write(p/"ci.json",enc(ci));verify_stage(p,r);change(p,key,"STAGED")
    print("WOKKER_MANAGEMENT_STAGED_OFF",key,r["commit"],flush=True)
def parse_bundle(b):
    q=dec(b)
    need(type(q)is dict and set(q)=={"format","repo","pr","commit","ci","files"} and q["format"] in ("WOKKER_STAGE_ONLY_PUBLIC_BUNDLE_V1","WOKKER_STAGE_ONLY_PUBLIC_BUNDLE_V2") and q["repo"]==REPO and type(q["pr"])is int and 0<q["pr"]<10000000 and type(q["commit"])is str and re.fullmatch(r"[a-f0-9]{40}",q["commit"]))
    v2=q["format"].endswith("_V2")
    def job_name(v):return type(v)is str and 1<=len(v)<=120 and v.isprintable()
    def jobs(v):
        return type(v)is list and 1<=len(v)<=8 and len(set(v))==len(v) and all(job_name(x) for x in v) if v2 else job_name(v)
    need(type(q["ci"])is dict and 1<=len(q["ci"])<=8 and all(type(k)is str and k.isdigit() and 1<=len(k)<=20 and jobs(v) for k,v in q["ci"].items()))
    def path_ok(k):
        if type(k)is not str or len(k)>240:return False
        if v2 and (k=="db.py" or k in {"assets/report-fonts/NotoSans-Regular.ttf","assets/report-fonts/NotoSans-Bold.ttf","assets/report-fonts/NotoSans-Medium.ttf"}):return True
        return re.fullmatch(r"(?:deploy|frontend|routes|utils|scripts|docs)/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*",k) is not None and all(t not in (".","..") for t in k.split("/"))
    files=q["files"];need(type(files)is dict and 1<=len(files)<=64 and all(path_ok(k) and pin(v) for k,v in files.items()))
    # Reject collisions between files and directory path prefixes.
    need(not any(a!=b and b.startswith(a+"/") for a in files for b in files))
    return q
def bundle_plan(n):return parse_bundle(raw(n,100000))
def stage_bundle(manifest,fetch=https):
    return stage_bundle_plan(bundle_plan(manifest),fetch)
def pinned_bundle(commit,path,digest,fetch=https):
    # A public manifest is data, never code. Digest is independently pinned
    # and path/repo fixed. No use of URL strings from manifests or redirects.
    need(type(commit)is str and re.fullmatch(r"[a-f0-9]{40}",commit) and type(path)is str and re.fullmatch(r"deploy/wokker_control_plane_off/manifests/[A-Za-z0-9_.-]+[.]json",path) and pin(digest))
    b=fetch("https://raw.githubusercontent.com/"+REPO+"/"+commit+"/"+path,100000)
    need(sha(b)==digest)
    return stage_bundle_plan(parse_bundle(b),fetch)
def stage_bundle_plan(q,fetch=https):
    # Generic public source transfer ONLY: no scripts are executed, no release
    # is entered into the executable allowlist, no service config is modified.
    key=sha(enc(q));dest=BASE/("bundle-"+key);need(not dest.exists())
    ci=ci_verify(q,fetch);blobs={};size=0
    for path,h in q["files"].items():
        b=fetch("https://raw.githubusercontent.com/"+REPO+"/"+q["commit"]+"/"+path);need(sha(b)==h);size+=len(b);need(size<=16_000_000);blobs[path]=b
    dest.mkdir(mode=0o700);(dest/"source").mkdir(mode=0o700);fsync_dir(BASE)
    for path,b in blobs.items():
        parent=dest/"source"
        for part in path.split("/")[:-1]:
            parent=parent/part
            if not parent.exists():parent.mkdir(mode=0o700);fsync_dir(parent.parent)
            folder(parent)
        write(parent/path.split("/")[-1],b)
    write(dest/"manifest.json",enc(q));write(dest/"ci.json",enc(ci))
    write(dest/"staged.json",enc(dict(format="WOKKER_PUBLIC_BUNDLE_STAGED_OFF_V1",manifest_sha256=key,ci_sha256=sha(enc(ci)),files=len(blobs),bytes=size,execution_allowed=False,activation_allowed=False)))
    print("WOKKER_PUBLIC_BUNDLE_STAGED_OFF",key,len(blobs),flush=True)
def unit_state(unit):
    need(unit in UNITS.values())
    try:
        x=subprocess.run(["/usr/bin/systemctl","show","--property=ActiveState","--property=SubState","--property=Result","--",unit],capture_output=True,timeout=5,env={"PATH":"/usr/bin:/bin","LANG":"C"},check=False)
        if x.returncode!=0:return dict(active="unknown",sub="unknown",result="unknown")
        vals=dict(line.split("=",1) for line in x.stdout.decode("ascii").splitlines())
        return dict(active=vals.get("ActiveState") if vals.get("ActiveState") in ACTIVE else "unknown",sub=vals.get("SubState") if vals.get("SubState") in SUB else "unknown",result=vals.get("Result") if vals.get("Result") in RESULT else "unknown")
    except (OSError,ValueError,UnicodeError,subprocess.TimeoutExpired):return dict(active="unknown",sub="unknown",result="unknown")
def exact_operator(p,r,mode,extra=()):
    need(mode in ("review","activate"));verify_stage(p,r)
    cmd=["/usr/bin/python3","-I","-B",str(p/r["operator"]),mode,"--source-dir",str(p/"source"),*extra]
    # The only runnable program is the compiled allowlist's exact SHA. No shell
    # or generic command/user script. Output persists solely as recognized markers.
    return subprocess.run(cmd,capture_output=True,timeout=150,env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},check=False)
def marker(output,expected,argument=None):
    if len(output)>400000:return False
    want=expected.encode()+(b" "+argument.encode() if argument else b"")
    return output.splitlines().count(want)==1
def plan_receipt(p,r):
    q=dec(raw(p/"review"/"review.json",500000));need(set(q)=={"plan","plan_pin"} and pin(q["plan_pin"]) and q["plan_pin"]==sha(enc(q["plan"])))
    v=q["plan"];need(v["format"]=="WOKKER_SALES_STATIC_ASSETS_HOTFIX_REVIEW_V1" and v["scope"]=="TRUSTED_NATIVE_REALDICTROW_AND_IMMUTABLE_PUBLIC_ASSETS_ONLY" and v["operator_sha256"]==r["files"][r["operator"]] and v["provider_calls"] is v["business_writes"] is v["session_revoke"] is v["primary_restart"] is v["caddy_restart"] is False and v["sidecar_restart"] is True)
    return q
def review(key):
    r=release(key);p=BASE/key;verify_stage(p,r);need(state(p)["phase"]=="STAGED" and not (p/"review").exists());(p/"review").mkdir(mode=0o700)
    try:
        out=exact_operator(p,r,"review",["--output-dir",str(p/"review")])
        q=plan_receipt(p,r);need(out.returncode==0 and marker(out.stdout,r["review_marker"],q["plan_pin"]))
    except Exception:change(p,key,"HELD",reason="REVIEW_NOT_VERIFIED");raise
    change(p,key,"REVIEWED",plan_pin=q["plan_pin"]);print("WOKKER_MANAGEMENT_REVIEWED_OFF",key,q["plan_pin"],flush=True)
def authorize(key,approval_ref):
    r=release(key);p=BASE/key;verify_stage(p,r);q=plan_receipt(p,r);st=state(p)
    need(st["phase"]=="REVIEWED" and st["plan_pin"]==q["plan_pin"] and type(approval_ref)is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",approval_ref))
    need(unit_state(UNITS["core"])=={"active":"inactive","sub":"dead","result":"success"} and not (p/"activation-permit.json").exists())
    need(sys.stdin.isatty());print("Separate approved core update boundary and exact module plan:",key,q["plan_pin"])
    need(input("Type 1 only after owner approves this exact plan and the core update boundary: ")=="1")
    need(unit_state(UNITS["core"])=={"active":"inactive","sub":"dead","result":"success"})
    v=dict(format="WOKKER_LOCAL_ACTIVATION_PERMIT_V1",release=key,commit=r["commit"],plan_pin=q["plan_pin"],approval_reference=approval_ref,expires_unix=int(time.time())+600,allow_exact_operator=True,core_update_boundary_authorized=True,provider_calls=False,core_restart=False)
    write(p/"activation-permit.json",enc(v));print("WOKKER_MANAGEMENT_EXACT_PERMIT_READY",key,flush=True)
def apply(key,approval_ref):
    r=release(key);p=BASE/key;verify_stage(p,r);q=plan_receipt(p,r);st=state(p)
    need(st["phase"]=="REVIEWED" and st["plan_pin"]==q["plan_pin"] and type(approval_ref)is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",approval_ref))
    # OFF by default. This initial release may only be activated at a separately
    # authorized update boundary, never while the existing core is running.
    # This CLI cannot stop/core-drain. Missing/unknown/failed is NOT permission.
    core=unit_state(UNITS["core"]);need(core=={"active":"inactive","sub":"dead","result":"success"})
    permit=dec(raw(p/"activation-permit.json",10000))
    need(type(permit)is dict and set(permit)=={"format","release","commit","plan_pin","approval_reference","expires_unix","allow_exact_operator","core_update_boundary_authorized","provider_calls","core_restart"} and permit["format"]=="WOKKER_LOCAL_ACTIVATION_PERMIT_V1" and permit["release"]==key and permit["commit"]==r["commit"] and permit["plan_pin"]==q["plan_pin"] and permit["approval_reference"]==approval_ref and type(permit["expires_unix"])is int and time.time()<permit["expires_unix"]<=time.time()+900 and permit["allow_exact_operator"] is permit["core_update_boundary_authorized"] is True and permit["provider_calls"] is permit["core_restart"] is False)
    need(sys.stdin.isatty());print("Exact requested update:",key,q["plan_pin"],"Only dedicated Sales web sidecar; no core/primary/worker/Caddy stop.")
    need(input("Type 1 to execute this exact plan, any other key cancels: ")=="1")
    need(unit_state(UNITS["core"])==core and time.time()<permit["expires_unix"])
    change(p,key,"APPLY_IN_PROGRESS",plan_pin=q["plan_pin"])
    try:
        res=exact_operator(p,r,"activate",["--review-receipt",str(p/"review"/"review.json"),"--approved-plan",q["plan_pin"],"--approval-ref",approval_ref])
        if res.returncode==0 and marker(res.stdout,r["apply_marker"],q["plan_pin"]):phase="APPLIED"
        elif res.returncode!=0 and marker(res.stdout,r["rollback_marker"]):phase="ROLLED_BACK"
        else:phase="UNCERTAIN"
    except Exception:phase="UNCERTAIN"
    change(p,key,phase,plan_pin=q["plan_pin"]);print("WOKKER_MANAGEMENT_"+phase,key,flush=True)
    need(phase=="APPLIED")
def recent_markers():
    result={}
    for key,allowed in MARKERS.items():
        try:
            x=subprocess.run(["/usr/bin/journalctl","--no-pager","--output=cat","--lines=100","--unit="+UNITS[key]],capture_output=True,timeout=5,env={"PATH":"/usr/bin:/bin","LANG":"C"},check=False)
            need(x.returncode==0 and len(x.stdout)<=400000)
            lines=x.stdout.splitlines()
            result[key]={m:sum(line==m.encode() or line.startswith(m.encode()+b" ") for line in lines) for m in allowed}
        except Exception:result[key]=None
    return result
def status():
    phases={}
    for key in RELEASES:
        p=BASE/key
        if not p.exists():phases[key]="OFF";continue
        try:
            q=state(p);need(q["format"]=="WOKKER_DEPLOYMENT_PHASE_V1" and q["release"]==key and q["phase"] in STATES);phases[key]=q["phase"]
        except Exception:phases[key]="HOLD"
    return dict(format="WOKKER_MANAGEMENT_STATUS_V1",observed_at=now(),units={k:unit_state(v) for k,v in UNITS.items()},releases=phases,recent_marker_counts=recent_markers(),management_write_api=False,provider_calls=False)
def export_status():
    # Separate read-only projection; no root queue/state mounted into web.
    p=Path("/run/wokker-management-status-v1")
    s=p.lstat();need(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==19002 and stat.S_IMODE(s.st_mode)==0o750)
    if (p/"status.json").exists():
        old=(p/"status.json").lstat();need(stat.S_ISREG(old.st_mode) and old.st_uid==0 and old.st_gid==19002 and stat.S_IMODE(old.st_mode)==0o440 and old.st_nlink==1)
    atomic(p/"status.json",enc(status()),0o440,19002)
def main():
    a=argparse.ArgumentParser();a.add_argument("mode",choices=("status","export-status","stage-bundle","stage-bundle-pinned","prepare","review","authorize","apply"));a.add_argument("release",nargs="?",choices=tuple(RELEASES));a.add_argument("--approval-ref");a.add_argument("--manifest");a.add_argument("--manifest-commit");a.add_argument("--manifest-path");a.add_argument("--manifest-sha");v=a.parse_args()
    need(os.geteuid()==0);folder(BASE)
    # Lock spans all queue operations; no other update can overlap or retry
    # an uncertain apply. No public socket, HTTP listener or root command broker.
    lock=os.open(BASE/"queue.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        st=os.fstat(lock);need(st.st_uid==0 and stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode)==0o600 and st.st_nlink==1)
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if v.mode=="stage-bundle-pinned":
            need(v.release is None and v.approval_ref is None and v.manifest is None)
            pinned_bundle(v.manifest_commit,v.manifest_path,v.manifest_sha);return
        need(v.manifest_commit is v.manifest_path is v.manifest_sha is None)
        if v.mode=="stage-bundle":
            need(v.release is None and v.approval_ref is None and v.manifest is not None)
            stage_bundle(Path(v.manifest));return
        need(v.manifest is None)
        if v.mode in ("status","export-status"):need(v.release is None and v.approval_ref is None);print(enc(status()).decode()) if v.mode=="status" else export_status()
        elif v.mode=="prepare":need(v.release is not None and v.approval_ref is None);prepare(v.release)
        elif v.mode=="review":need(v.release is not None and v.approval_ref is None);review(v.release)
        else:
            need(v.release is not None and v.approval_ref is not None)
            for k in RELEASES:
                if k!=v.release and (BASE/k).exists():need(state(BASE/k)["phase"] not in ("APPLY_IN_PROGRESS","UNCERTAIN"))
            (authorize if v.mode=="authorize" else apply)(v.release,v.approval_ref)
    finally:os.close(lock)
if __name__=="__main__":
    try:main()
    except Exception as e:print("WOKKER_MANAGEMENT_HOLD",type(e).__name__,flush=True);raise SystemExit(78) from None
