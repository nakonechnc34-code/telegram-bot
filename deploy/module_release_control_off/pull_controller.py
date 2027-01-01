"""Fixed pull controller; OFF unless independently installed/approved on host.

No downloaded executable is run. Native adapters are root-owned pinned local
programs; all inputs are strict scalar identifiers. No SQL or provider calls.
"""
import contextlib, datetime as dt, fcntl, hashlib, json, os, re, stat
import subprocess, tempfile
from pathlib import Path

REPO="nakonechnc34-code/telegram-bot"
WORKFLOW=REPO+"/.github/workflows/module-release-publish-off.yml"
ROOT=Path("/etc/wokker-release")
STATE=Path("/var/lib/wokker-release")
GH=Path("/usr/bin/gh")
MODULES={"employee-entry-sales":"ghcr.io/nakonechnc34-code/wokker-employee-entry-sales",
         "core":"ghcr.io/nakonechnc34-code/wokker-core"}
HEX=re.compile(r"[0-9a-f]{64}\Z")
COMMIT=re.compile(r"[0-9a-f]{40}\Z")
DIGEST=re.compile(r"sha256:[0-9a-f]{64}\Z")
MAX=65536
class Hold(Exception): pass
def need(ok):
    if not ok: raise Hold("HOLD")
def sha(raw): return hashlib.sha256(raw).hexdigest()
def pairs(values):
    out={}
    for k,v in values:
        need(k not in out);out[k]=v
    return out
def decode(raw):
    need(type(raw) is bytes and 0<len(raw)<=MAX)
    return json.loads(raw,object_pairs_hook=pairs)
def matches(rx,v): return type(v) is str and bool(rx.fullmatch(v))
def exact(obj,keys): return type(obj) is dict and set(obj)==set(keys.split())
def generation(v):return type(v) is int and 0<=v<2**31
def now():return dt.datetime.now(dt.timezone.utc)
def parse(raw,module,baseline,policy,clock):
    m=decode(raw)
    need(exact(m,"schema module source_commit expected_generation expected_previous image_digest recipe_sha256 run_id created_utc") and
         m["schema"]=="WOKKER_MODULE_RELEASE_V2" and m["module"]==module and module in MODULES)
    need(matches(COMMIT,m["source_commit"]) and matches(DIGEST,m["image_digest"]) and
         matches(DIGEST,m["expected_previous"]) and matches(HEX,m["recipe_sha256"]) and
         type(m["run_id"]) is int and 0<m["run_id"]<2**63 and generation(m["expected_generation"]) and m["expected_generation"]<2**31-1)
    need(m["expected_generation"]==baseline["generation"] and m["expected_previous"]==baseline["digest"] and
         m["image_digest"]!=baseline["digest"] and m["source_commit"]!=baseline["source_commit"] and
         m["recipe_sha256"] in policy["recipes"])
    t=dt.datetime.strptime(m["created_utc"],"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    need(dt.timedelta(minutes=-2)<=clock-t<=dt.timedelta(hours=24))
    return m

def secure_dir(path):
    s=path.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_mode&0o022==0)
    need(path.resolve()==path)
def secure_bytes(path):
    s=path.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and s.st_mode&0o022==0 and path.resolve()==path)
    need(s.st_size<=MAX)
    return path.read_bytes()
def executable(path,pin):
    s=path.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and s.st_mode&0o022==0 and s.st_mode&0o111 and path.resolve()==path)
    need(s.st_size<128*1024**2 and sha(path.read_bytes())==pin)
def atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        name=f.name;os.fchmod(f.fileno(),0o600)
        f.write((json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode())
        f.flush();os.fsync(f.fileno())
    try:
        os.replace(name,path);sync_dir(path.parent)
    finally:
        if os.path.exists(name):os.unlink(name)
def sync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
@contextlib.contextmanager
def lock(path):
    fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        st=os.fstat(fd);need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_mode&0o077==0 and st.st_nlink==1)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
    finally:os.close(fd)

def run(argv,timeout=60):
    # No shell, no request-supplied environment, no stdout/secret echo.
    result=subprocess.run([str(x) for x in argv],stdin=subprocess.DEVNULL,
      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout,check=False,
      env={"PATH":"/usr/bin:/bin","HOME":"/var/lib/wokker-release","GH_PROMPT_DISABLED":"1","GH_NO_UPDATE_NOTIFIER":"1"})
    need(result.returncode==0)

def query(*args):
    r=subprocess.run([str(GH),"api",*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
      stderr=subprocess.DEVNULL,timeout=30,check=False,
      env={"PATH":"/usr/bin:/bin","HOME":"/var/lib/wokker-release","GH_PROMPT_DISABLED":"1","GH_NO_UPDATE_NOTIFIER":"1"})
    need(r.returncode==0 and len(r.stdout)<=MAX)
    return r.stdout
def attest(path,manifest,policy):
    executable(GH,policy["gh_sha256"])
    common=[GH,"attestation","verify","--repo",REPO,"--signer-workflow",WORKFLOW,
            "--source-ref","refs/heads/main","--source-digest",manifest["source_commit"],"--deny-self-hosted-runners"]
    # The signer path alone is insufficient: verify the exact immutable
    # workflow blob independently, as well as a completed main push run.
    source=manifest["source_commit"]
    blob=query("/repos/"+REPO+"/contents/.github/workflows/module-release-publish-off.yml?ref="+source,"--jq",".sha").decode("ascii").strip()
    need(blob==policy["workflow_blob"])
    r=decode(query("/repos/"+REPO+"/actions/runs/"+str(manifest["run_id"]),
      "--jq","{head_sha,event,head_branch,status,conclusion,path}"))
    need(r=={"head_sha":source,"event":"push","head_branch":"main","status":"completed",
             "conclusion":"success","path":".github/workflows/module-release-publish-off.yml"})
    run(common+[str(path)],120)
    run(common+["oci://"+MODULES[manifest["module"]]+"@"+manifest["image_digest"]],120)

class Adapter:
    def __init__(self,module,policy):
        self.module=module;self.path=ROOT/("adapter-"+module);self.pin=policy["adapter_sha256"]
    def action(self,verb,old,new):
        need(verb in {"prepare","candidate-health","switch","active-health","rollback","old-health"})
        executable(self.path,self.pin)
        run([self.path,verb,MODULES[self.module]+"@"+old,MODULES[self.module]+"@"+new],180)

def transition(directory,raw,manifest,baseline,adapter):
    pending=directory/"pending.json";state=directory/"state.json"
    need(not os.path.lexists(pending))
    old=baseline["digest"];new=manifest["image_digest"]
    atomic(pending,{"schema":"WOKKER_RELEASE_PENDING_V1","manifest_sha256":sha(raw),
                    "old":old,"new":new,"generation":baseline["generation"]})
    try:
        adapter.action("prepare",old,new)
        adapter.action("candidate-health",old,new)
        adapter.action("switch",old,new)
        adapter.action("active-health",old,new)
    except Exception:
        try:
            adapter.action("rollback",old,new)
            adapter.action("old-health",old,new)
        except Exception:
            return "ROLLBACK_UNCERTAIN_HOLD"
        # Keep a durable failure receipt. Never retry this generation silently.
        return "ROLLBACK_VERIFIED_HOLD"
    try:
        atomic(state,{"schema":"WOKKER_RELEASE_STATE_V1","generation":baseline["generation"]+1,
                      "digest":new,"source_commit":manifest["source_commit"]})
        receipt=directory/("receipt-"+str(baseline["generation"]+1)+".json")
        need(not os.path.lexists(receipt))
        atomic(receipt,{"schema":"WOKKER_RELEASE_RECEIPT_V1","manifest_sha256":sha(raw),"run_id":manifest["run_id"],
               "source_commit":manifest["source_commit"],"old":old,"new":new,"generation":baseline["generation"]+1})
        # Crash between state write and unlink intentionally leaves HOLD.
        pending.unlink();sync_dir(directory)
    except Exception:return "COMMIT_UNCERTAIN_HOLD"
    return "ACTIVE"

def poll(module,directory,policy,baseline):
    # Discovery is only a hint. gh downloads exact release tag
    # derived from canonical source SHA; attestations independently verify.
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        tmp=Path(tmp);destination=tmp/"release.json"
        executable(GH,policy["gh_sha256"])
        q=".[] | select(.draft == false and .prerelease == false) | .tag_name"
        r=subprocess.run([str(GH),"api","/repos/"+REPO+"/releases?per_page=20","--jq",q],
          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30,check=False,
          env={"PATH":"/usr/bin:/bin","HOME":"/var/lib/wokker-release","GH_PROMPT_DISABLED":"1","GH_NO_UPDATE_NOTIFIER":"1"})
        need(r.returncode==0 and len(r.stdout)<=4096)
        prefix="wokker-"+module+"-"
        tags=[x for x in r.stdout.decode("ascii").splitlines() if x.startswith(prefix) and matches(COMMIT,x[len(prefix):])]
        need(len(tags)==len(set(tags)))
        # Only newest matching release; never skip a failed/latest record.
        if not tags:return "NO_RELEASE"
        tag=tags[0]
        if tag[len(prefix):]==baseline["source_commit"]:return "UP_TO_DATE"
        run([GH,"release","download",tag,"--repo",REPO,"--pattern","release.json","--dir",tmp],60)
        raw=secure_bytes(destination);m=parse(raw,module,baseline,policy,now())
        need(m["source_commit"]==tag[len(prefix):])
        attest(destination,m,policy)
        return transition(directory,raw,m,baseline,Adapter(module,policy))

def main():
    # Static shipped config is absent; nothing is polled until explicit host install.
    need(os.geteuid()==0)
    secure_dir(ROOT);secure_dir(STATE)
    p=decode(secure_bytes(ROOT/"policy.json"))
    need(exact(p,"schema enabled modules") and p["schema"]=="WOKKER_RELEASE_POLICY_V1" and p["enabled"] is True and type(p["modules"]) is dict and set(p["modules"])<=set(MODULES))
    unhealthy=False
    for module,policy in p["modules"].items():
        need(exact(policy,"enabled recipes adapter_sha256 gh_sha256 workflow_blob") and type(policy["enabled"]) is bool and
             type(policy["recipes"]) is list and 0<len(policy["recipes"])<=8 and all(matches(HEX,x) for x in policy["recipes"]) and
             matches(HEX,policy["adapter_sha256"]) and matches(HEX,policy["gh_sha256"]) and matches(COMMIT,policy["workflow_blob"]))
        if not policy["enabled"]:continue
        try:
            directory=STATE/module;secure_dir(directory)
            with lock(directory/"lock"):
                need(not os.path.lexists(directory/"pending.json"))
                baseline=decode(secure_bytes(directory/"state.json"))
                need(exact(baseline,"schema generation digest source_commit") and baseline["schema"]=="WOKKER_RELEASE_STATE_V1" and
                     generation(baseline["generation"]) and matches(DIGEST,baseline["digest"]) and matches(COMMIT,baseline["source_commit"]))
                result=poll(module,directory,policy,baseline)
                print(module,result,flush=True)
                unhealthy |= result.endswith("HOLD")
        except Exception:
            print(module,"HOLD",flush=True);unhealthy=True
    need(not unhealthy)
if __name__=="__main__":
    try:main()
    except Exception:print("WOKKER_RELEASE_CONTROLLER_HOLD",flush=True);raise SystemExit(78)
