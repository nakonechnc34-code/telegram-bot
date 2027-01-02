"""OFF GitHub-approved release recognition; isolated fixture executor only.
No actual deployment, Docker socket, shell, core restart or web action route.
"""
import argparse,fcntl,hashlib,hmac,json,os,re,ssl,stat,time,urllib.request
from pathlib import Path
from wokkerctl_off import REPO,BASE,enc,dec,sha,need,raw,folder,write,atomic,NoRedirect,ci_verify,pin
MODULES=frozenset({"sales","control","orders","schedule","tabell","admin"})
ROOT=BASE/"approved-release-off"
API="https://api.github.com/repos/"+REPO
DIGEST=re.compile(r"sha256:[a-f0-9]{64}")
TAG=re.compile(r"wokker-([a-z]+)-v([1-9][0-9]{0,8})")
def manifest(rawbytes):
    q=dec(rawbytes)
    need(type(q)is dict and set(q)=={"format","repo","module","version","tag","commit","image_digest","pr","ci","source_bundle_sha256","approval_reference","core_restart","provider_calls","business_writes"}
        and q["format"]=="WOKKER_APPROVED_MODULE_RELEASE_V1" and q["repo"]==REPO and q["module"] in MODULES
        and type(q["version"])is int and 0<q["version"]<=999999999 and q["tag"]==f'wokker-{q["module"]}-v{q["version"]}'
        and type(q["commit"])is str and re.fullmatch(r"[a-f0-9]{40}",q["commit"]) and type(q["image_digest"])is str and DIGEST.fullmatch(q["image_digest"])
        and type(q["pr"])is int and q["pr"]>0 and pin(q["source_bundle_sha256"]) and type(q["approval_reference"])is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",q["approval_reference"])
        and q["core_restart"] is q["provider_calls"] is q["business_writes"] is False)
    need(type(q["ci"])is dict and 1<=len(q["ci"])<=8 and all(type(k)is str and k.isdigit() and 1<=len(k)<=20 and type(v)is list and 1<=len(v)<=8 and all(type(x)is str and x.isprintable() and 1<=len(x)<=120 for x in v) and len(set(v))==len(v) for k,v in q["ci"].items()))
    return q
class PrivateGithub:
    """Fixed repo GET-only; root private token file, no URL or log exposure.
    Fine-grained token: Contents read, Actions read, Pull requests read.
    No redirects (including release asset CDN); use authenticated Contents
    release-body JSON for the immutable manifest instead of binary asset redirects.
    """
    def __init__(self,path):
        b=raw(Path(path),4096,0o400);need(re.fullmatch(rb"[A-Za-z0-9_]{20,300}",b));self._token=b.decode()
    def __call__(self,url):
        need(type(url)is str and url.startswith(API+"/") and re.fullmatch(r"/(?:releases/tags/wokker-[a-z]+-v[1-9][0-9]*|git/ref/tags/wokker-[a-z]+-v[1-9][0-9]*|pulls/[0-9]+|actions/runs/[0-9]+(?:/jobs)?)",url[len(API):]))
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        req=urllib.request.Request(url,method="GET",headers={"Authorization":"Bearer "+self._token,"Accept":"application/vnd.github+json","User-Agent":"WOKKER-Release-Reader/1"})
        with opener.open(req,timeout=20) as res:
            need(res.status==200 and res.geturl()==url);b=res.read(1000001);need(0<len(b)<=1000000);return b
def recognize(tag,approval,fetch):
    need(type(tag)is str and TAG.fullmatch(tag))
    need(type(approval)is dict and set(approval)=={"format","tag","manifest_sha256","commit","image_digest","approval_reference","expires_unix","fixture_only"} and approval["format"]=="WOKKER_RELEASE_OWNER_APPROVAL_V1" and approval["tag"]==tag and pin(approval["manifest_sha256"]) and approval["fixture_only"] is True and type(approval["expires_unix"])is int and time.time()<approval["expires_unix"]<=time.time()+86400)
    rev=dec(fetch(API+"/releases/tags/"+tag));need(rev["tag_name"]==tag and rev["draft"] is rev["prerelease"] is False and rev["immutable"] is True)
    ref=dec(fetch(API+"/git/ref/tags/"+tag));need(ref["ref"]=="refs/tags/"+tag and ref["object"]["type"]=="commit" and ref["object"]["sha"]==approval["commit"])
    need(type(rev["body"])is str);b=rev["body"].encode("utf-8")
    need(0<len(b)<=65536 and sha(b)==approval["manifest_sha256"])
    q=manifest(b);need(q["tag"]==tag and all(q[k]==approval[k] for k in ("commit","image_digest","approval_reference")))
    ci=ci_verify(q,fetch)
    return dict(format="WOKKER_RECOGNIZED_RELEASE_OFF_V1",manifest=q,manifest_sha256=sha(b),ci=ci,release_id=rev["id"],approval_sha256=sha(enc(approval)),execution_allowed=False,activation_allowed=False)
def verify_bundle(receipt,base=BASE):
    q=receipt["manifest"];key=q["source_bundle_sha256"];p=folder(base/("bundle-"+key));folder(p/"source")
    from wokkerctl_off import parse_bundle
    mb=raw(p/"manifest.json",100000);bundle=parse_bundle(mb);need(sha(enc(bundle))==key and bundle["commit"]==q["commit"] and bundle["pr"]==q["pr"] and bundle["ci"]==q["ci"])
    ci=raw(p/"ci.json",100000);proof=dec(raw(p/"staged.json",10000))
    need(proof["format"]=="WOKKER_PUBLIC_BUNDLE_STAGED_OFF_V1" and proof["manifest_sha256"]==key and proof["ci_sha256"]==sha(ci) and proof["execution_allowed"] is proof["activation_allowed"] is False and proof["files"]==len(bundle["files"]))
    for path,digest in bundle["files"].items():need(sha(raw(p/"source"/path))==digest)
    return True
def ledger(root):
    p=root/"ledger.json"
    if not p.exists():return {}
    q=dec(raw(p));need(type(q)is dict and set(q)<=MODULES)
    return q
def stage(root,receipt):
    folder(root);q=receipt["manifest"];m=q["module"];l=ledger(root);old=l.get(m)
    if old:
        # identical version and receipt idempotent; failed/uncertain terminal
        # records never trigger another execution.
        if old["version"]==q["version"]:
            need(old["manifest_sha256"]==receipt["manifest_sha256"]);return old
        need(q["version"]>old["version"] and old["state"] in ("APPLIED_FIXTURE","ROLLED_BACK_FIXTURE"))
    p=root/(q["tag"]+".json");need(not p.exists());write(p,enc(receipt))
    x=dict(version=q["version"],manifest_sha256=receipt["manifest_sha256"],state="STAGED_OFF",image_digest=q["image_digest"])
    l[m]=x;atomic(root/"ledger.json",enc(l));return x
class FixtureExecutor:
    """Only deterministic in-memory service map, never real services."""
    def __init__(self,services):
        self.services=dict(services);self.events=[]
    def switch(self,module,digest,healthy):
        need(module in MODULES and module in self.services and DIGEST.fullmatch(digest))
        before=dict(self.services);old=before[module];self.events.append((module,"maintenance"))
        self.services[module]=digest;self.events.append((module,"candidate"))
        if healthy:self.events.append((module,"healthy"));result="APPLIED_FIXTURE"
        else:self.services[module]=old;self.events.append((module,"rollback"));result="ROLLED_BACK_FIXTURE"
        self.events.append((module,"maintenance_off"))
        need(all(self.services[k]==v for k,v in before.items() if k!=module))
        return result
def execute_fixture(root,receipt,executor,healthy):
    q=receipt["manifest"];m=q["module"];l=ledger(root);s=l[m]
    need(type(executor)is FixtureExecutor and type(healthy)is bool and s["state"]=="STAGED_OFF" and s["manifest_sha256"]==receipt["manifest_sha256"])
    s["state"]="EXECUTING_FIXTURE";atomic(root/"ledger.json",enc(l))
    try:s["state"]=executor.switch(m,q["image_digest"],healthy)
    except Exception:s["state"]="UNCERTAIN_FIXTURE"
    atomic(root/"ledger.json",enc(l));return s["state"]
def main():
    a=argparse.ArgumentParser();a.add_argument("tag");a.add_argument("--approval",required=True);a.add_argument("--token-file",required=True);v=a.parse_args()
    need(os.geteuid()==0);root=folder(ROOT)
    fd=os.open(root/"release.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd);need(s.st_uid==0 and stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        approval=dec(raw(Path(v.approval),10000));r=recognize(v.tag,approval,PrivateGithub(v.token_file));verify_bundle(r);stage(root,r)
        print("WOKKER_RELEASE_RECOGNIZED_STAGED_OFF",v.tag,r["manifest_sha256"])
    finally:os.close(fd)
if __name__=="__main__":
    try:main()
    except Exception:print("WOKKER_RELEASE_RECOGNITION_HOLD_NO_ACTIVATION");raise SystemExit(78) from None
