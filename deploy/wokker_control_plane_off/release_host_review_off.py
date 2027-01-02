"""Root-only operational review. No network, token access, execution, activation."""
import hashlib,json,os,stat,sys
from pathlib import Path
BASE=Path("/mnt/wokker-db-secure/wokker-management-off-v1")
KEY="465fb7b857807ad17506ccf64ec7811dc2a8e562e233d8b51bbaa2d1b7648cc2"
COMMIT="4a9c3ee45a1b55a5204538f701a675a674d6ba5a"
FILES={"deploy/wokker_control_plane_off/approved_release_off.py":"10b3cc4bc9f2057a8c7e4ab5c67f4eb9d2fbbc0c32ccf906f386e4ee0996e63b","deploy/wokker_control_plane_off/wokkerctl_off.py":"21c7325ad8207cf59f8c30d1e2defe0ac55f2f6800beb716c2142d8ee48e300c","deploy/wokker_control_plane_off/APPROVED_RELEASE_OFF.md":"f48159cd9a841ca3820e5b3ad2a41af5f32c326f39e91ebd334bdf198cc46033"}
CI={"53291047254":"isolated","53291047303":"isolated"}
def need(v):
    if not v:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(q):return json.dumps(q,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
def pairs(xs):
    d=dict(xs);need(len(d)==len(xs));return d
def dec(b):return json.loads(b,object_pairs_hook=pairs)
def folder(p):
    s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700)
def raw(p,limit=1000000):
    s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 0<s.st_size<=limit)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        need(os.fstat(f.fileno())==s);b=f.read(limit+1);need(len(b)==s.st_size);return b
def review(base=BASE):
    folder(base);p=base/("bundle-"+KEY);folder(p);folder(p/"source")
    q=dec(raw(p/"manifest.json"));need(sha(enc(q))==KEY and q["commit"]==COMMIT and q["files"]==FILES and q["pr"]==1186 and q["ci"]=={k:[v] for k,v in CI.items()})
    c=raw(p/"ci.json");ci=dec(c);need(ci["commit"]==COMMIT and ci["pr"]==1186 and len(ci["jobs"])==2 and {j["run_id"]:j["name"] for j in ci["jobs"]}==CI and all(j["conclusion"]=="success" for j in ci["jobs"]))
    r=dec(raw(p/"staged.json"));need(r["manifest_sha256"]==KEY and r["ci_sha256"]==sha(c) and r["files"]==len(FILES) and r["execution_allowed"] is r["activation_allowed"] is False)
    for path,pin in FILES.items():need(sha(raw(p/"source"/path))==pin)
    # No credential file is read or requested. No production service,
    # Docker or source execution. Output is bounded aggregate only.
    return dict(format="WOKKER_RELEASE_HOST_REVIEW_OFF_V1",commit=COMMIT,bundle_sha256=KEY,files=len(FILES),exact_ci_jobs=2,github_private_auth="NOT_CHECKED_NOT_CONFIGURED_BY_REVIEW",execution_allowed=False,activation_allowed=False,provider_calls=False,core_restart=False)
if __name__=="__main__":
    try:need(os.geteuid()==0 and len(sys.argv)==1);print(enc(review()).decode())
    except Exception:print("WOKKER_RELEASE_HOST_REVIEW_HOLD");raise SystemExit(78) from None
