"""First exact scoped-reader generation staging OFF; no provider/DB/public run.

Root-only source and immutable transfer reviewed by hashes. No portal/data
publication, no group write, no credentials. Reader still requires its own
role and route activation approval. Older sources explicitly report age.
"""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,importlib.util,json,os,re,stat,sys
ROOT=Path("/mnt/wokker-db-secure")
SOURCE="sales-core-combined-metrics-refresh-v1"
TARGET="sales-core-normalized-reader-v1"
EVIDENCE="sales-core-normalized-reader-evidence-v1"
GID=11008
FILES=("combined-metrics.json","source-review.json","transfer-receipt.json","stage-result.json")
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def read(p,owner=0,mode=0o400,limit=8000000):
    need(p.is_absolute() and p.resolve()==p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==owner and stat.S_IMODE(m.st_mode)==mode and m.st_nlink==1 and 0<m.st_size<=limit)
        data=f.read(limit+1);need(len(data)==m.st_size);return data
def write(p,b,mode=0o400,gid=0):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:
        os.fchown(w.fileno(),0,gid);os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def sync(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def load(p,pin):
    p=Path(p);raw=read(p,mode=0o644);need(sha(raw)==pin)
    spec=importlib.util.spec_from_file_location("verified_standing_publication",p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def collect(m,root,expected):
    p=root/SOURCE;s=p.lstat();need(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700 and {x.name for x in p.iterdir()}==set(FILES))
    raw={n:read(p/n) for n in FILES};need([sha(raw[n]) for n in FILES]==list(expected))
    vals=[json.loads(raw[n]) for n in FILES];need(all(enc(v)==raw[n] for n,v in zip(FILES,vals)))
    source,review,transfer,stage=vals;t=datetime.now(timezone.utc)
    pointer=m._proposed_pointer(source,review,transfer,stage,None,None,None,"review-only-not-activation",t,False,False)
    proof=dict(format="WOKKER_SALES_CORE_READER_GENERATION_REVIEW_V1",exact_hashes={n:sha(raw[n]) for n in FILES},generation=pointer["generation"],
       source_completed_at=source["completion_receipt_time"],present_point_days=source["present_point_days"],unknown_point_days=source["unknown_point_days"],
       hourly_matched_point_days=source["hourly_matched_point_days"],payment_matched_point_days=source["payment_matched_point_days"],
       target_uid=10008,target_gid=GID,public_activation=False,provider_calls=False,business_writes=False)
    return proof,raw,vals
def stage(m,root,proof,raw,vals,approval):
    target=root/TARGET;ev=root/EVIDENCE;need(not os.path.lexists(target) and not os.path.lexists(ev) and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval))
    p=m._proposed_pointer(*vals,None,None,None,approval,datetime.now(timezone.utc),False,False)
    need(p["generation"]==proof["generation"]);target.mkdir(mode=0o750);os.chown(target,0,GID);os.chmod(target,0o750);sync(root)
    g=target/p["generation"];g.mkdir(mode=0o750);os.chown(g,0,GID);os.chmod(g,0o750)
    for n in FILES:write(g/n,raw[n],0o440,GID)
    sync(g);sync(target);m.atomic_pointer(target,None,p)
    ev.mkdir(mode=0o700);sync(root)
    write(ev/"reader-stage-root.json",enc(dict(format="WOKKER_SALES_CORE_READER_STAGE_ROOT_V1",review_sha256=sha(enc(proof)),pointer_sha256=sha(enc(p)),approval_reference=approval,public_activation=False)))
    sync(ev)
    return p,m.read_health(p,vals[0],datetime.now(timezone.utc))
def main(mode,publication,publication_pin,normalized,review_pin,transfer_pin,stage_pin,*args):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and ROOT.resolve()==ROOT and ROOT.is_mount() and len(Path("/proc/swaps").read_text().splitlines())==1)
    m=load(publication,publication_pin);expected=[normalized,review_pin,transfer_pin,stage_pin];need(all(m.pin(x) for x in expected))
    proof,raw,vals=collect(m,ROOT,expected)
    if mode=="--review":
        need(len(args)==1);p=Path(args[0]);need(p.parent==Path("/dev/shm"));write(p,enc(proof))
        print("CORE_SALES_READER_GENERATION_REVIEW_OFF",sha(enc(proof)),proof["generation"],proof["present_point_days"],proof["unknown_point_days"],flush=True);return
    need(mode=="--stage" and len(args)==3)
    path,digest,approval=args;review=read(Path(path));need(sha(review)==digest and review==enc(proof))
    p,h=stage(m,ROOT,proof,raw,vals,approval)
    print("CORE_SALES_READER_GENERATION_STAGED_NO_PUBLIC_ACTIVATION",sha(enc(p)),h["status"],h["age_seconds"],flush=True)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_SALES_READER_STAGE_OFF")
    else:
        try:main(*sys.argv[1:])
        except BaseException:print("CORE_SALES_READER_STAGE_HOLD_NO_PUBLIC_ACTIVATION",flush=True);raise SystemExit(78) from None
