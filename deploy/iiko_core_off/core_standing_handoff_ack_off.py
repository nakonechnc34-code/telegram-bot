"""Root-controlled acknowledgement between completed standing generations.

The worker never writes the ACK directory; exact RO mount is required.
ACK proves private source transfer only, not public publication. Missing or
wrong ACK stops cleanly before another provider request.
"""
from pathlib import Path
import json,os,stat,time,re
from datetime import datetime,timezone,timedelta
def need(v):
    if not v:raise ValueError("HOLD")
def pin(v):need(type(v)is str and re.fullmatch("[a-f0-9]{64}",v));return v
def validate(doc,batch,result_sha):
    need(set(doc)=={"batch","result_sha256","source_review_sha256","normalized_sha256","stage_result_sha256","publication_allowed"}
      and type(doc["batch"])is int and doc["batch"]==batch and doc["result_sha256"]==pin(result_sha) and doc["publication_allowed"] is False)
    for k in ("source_review_sha256","normalized_sha256","stage_result_sha256"):pin(doc[k])
    return doc
def read(directory,batch,result_sha):
    d=Path(directory);f=d/("generation-"+str(batch)+".ack");need(d.is_absolute() and d.resolve()==d)
    try:fd=os.open(f,os.O_RDONLY|os.O_NOFOLLOW)
    except FileNotFoundError:return None
    with os.fdopen(fd,"rb") as r:
        m=os.fstat(r.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_gid==10011 and stat.S_IMODE(m.st_mode)==0o440 and m.st_nlink==1 and 0<m.st_size<4096)
        b=r.read(4096);need(len(b)==m.st_size);return validate(json.loads(b),batch,result_sha)
def wait(directory,batch,result_sha,expires,clock=time.monotonic,sleep=time.sleep,read_ack=read,require_mount=True):
    d=Path(directory)
    if require_mount:
        need(d==Path("/handoff-ack"))
        m=d.lstat();need(d.resolve()==d and stat.S_ISDIR(m.st_mode) and m.st_uid==0 and m.st_gid==10011 and stat.S_IMODE(m.st_mode)==0o750 and os.statvfs(d).f_flag&os.ST_RDONLY)
        mounts=[l.split(" - ",1)[0].split() for l in Path("/proc/self/mountinfo").read_text().splitlines()]
        matched=[x for x in mounts if x[4]==str(d)];need(len(matched)==1 and "ro" in matched[0][5].split(","))
    deadline=clock()+60
    while clock()<deadline and datetime.now(timezone.utc)+timedelta(seconds=30)<expires:
        ack=read_ack(d,batch,result_sha)
        if ack is not None:return validate(ack,batch,result_sha)
        sleep(min(.5,max(0,deadline-clock())))
    return None
def write(directory,doc):
    d=Path(directory);s=d.lstat();need(d.is_absolute() and d.resolve()==d and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==10011 and stat.S_IMODE(s.st_mode)==0o750)
    validate(doc,doc["batch"],doc["result_sha256"]);f=d/("generation-"+str(doc["batch"])+".ack")
    fd=os.open(f,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:
        os.fchown(w.fileno(),0,10011);os.fchmod(w.fileno(),0o440);w.write(json.dumps(doc,sort_keys=True,separators=(",",":")).encode());w.flush();os.fsync(w.fileno())
    df=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(df)
    finally:os.close(df)
if __name__=="__main__":print("CORE_STANDING_HANDOFF_ACK_OFF")
