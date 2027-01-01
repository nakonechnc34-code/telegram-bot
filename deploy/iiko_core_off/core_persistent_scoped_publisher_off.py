"""Root scoped Sales reader generation V2 publisher, no provider/DB calls.

Invoked only by exact persistent host after root ledger-verified private
handoff. Atomic pointer update is separate from unrestricted public
publication, and uses existing approved read-only reader group mount.
"""
from pathlib import Path
import hashlib,json,os,stat
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
FILES=("combined-metrics.json","source-review.json","transfer-receipt.json","stage-result.json")
GID=11008
def read(p,gid,mode,limit=8000000):
    need(p.is_absolute() and p.resolve()==p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==gid and stat.S_IMODE(m.st_mode)==mode and m.st_nlink==1 and 0<m.st_size<=limit)
        data=f.read(limit+1);need(len(data)==m.st_size);return data
def write(p,b,gid,mode):
    fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:os.fchown(w.fileno(),0,gid);os.fchmod(w.fileno(),mode);w.write(b);w.flush();os.fsync(w.fileno())
def sync(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def directory(p,gid,mode):
    m=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(m.st_mode) and m.st_uid==0 and m.st_gid==gid and stat.S_IMODE(m.st_mode)==mode)
def four(pub,path,gid,mode):
    directory(path,gid,0o700 if gid==0 else 0o750)
    need({x.name for x in path.iterdir()}==set(FILES))
    raw=[read(path/n,gid,mode) for n in FILES];vals=[json.loads(b) for b in raw]
    need(all(pub.enc(v)==b for v,b in zip(vals,raw)));return raw,vals
def publish(pub,idx,root,source_dir,receipt,authority,t):
    need(os.geteuid()==0 and authority["allow_live_scoped_reader_transfer"] is True and authority["scoped_reader_only"] is True and receipt["publication_allowed"] is False)
    target=root/"sales-core-normalized-reader-v1";directory(target,GID,0o750)
    raw,vals=four(pub,source_dir,0,0o400);source,review,transfer,stage=vals
    need(review["action"]=="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY" and transfer["action"]=="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF"
      and [sha(raw[i]) for i in (0,1,3)]==[receipt["normalized_sha256"],receipt["source_review_sha256"],receipt["stage_result_sha256"]]
      and receipt["result_sha256"]==review["recorded_cycles"][0]["result_sha256"] and transfer["owner_approval_reference"]==authority["owner_reference"])
    current=read(target/"current.json",GID,0o440,16384);prev=idx.validate_reader_pointer(json.loads(current));need(pub.enc(prev)==current)
    prevraw,prevvals=four(pub,target/prev["generation"],GID,0o440);need([sha(b) for b in prevraw]==[prev[k] for k in ("normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256")])
    prev_source,prev_review,_,_=prevvals
    if prev["format"]==idx.POINTER:
        oldidx=read(target/(prev["day_index_sha256"]+".index.json"),GID,0o440);need(sha(oldidx)==prev["day_index_sha256"]);index=idx.validate_index(json.loads(oldidx))
    else:
        need(prev["previous_generation"] is None);index=idx.advance(None,prev,prev_source)
    nextp,nexti=idx.build_next(prev,index,prev_source,prev_review,source,review,transfer,stage,authority["owner_reference"],t,allow_live_verified=True)
    g=target/nextp["generation"];need(not os.path.lexists(g))
    g.mkdir(mode=0o750);os.chown(g,0,GID);os.chmod(g,0o750)
    for n,b in zip(FILES,raw):write(g/n,b,GID,0o440)
    sync(g);sync(target)
    indexfile=target/(nextp["day_index_sha256"]+".index.json");need(not os.path.lexists(indexfile))
    write(indexfile,pub.enc(nexti),GID,0o440);sync(target)
    idx.atomic_pointer_v2(target,current,nextp)
    return dict(pointer_sha256=sha(pub.enc(nextp)),generation=nextp["generation"],day_index_sha256=nextp["day_index_sha256"],publication_allowed=False)
if __name__=="__main__":print("CORE_PERSISTENT_SCOPED_V2_PUBLISHER_OFF")
