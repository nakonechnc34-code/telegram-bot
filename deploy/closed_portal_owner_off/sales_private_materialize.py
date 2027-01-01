"""Root-only handoff of the verified private CORE preview to a bounded Sales peer.

No PG/provider. Output is a new root-owned group-readable immutable file,
never a last-good or published snapshot. Exact historical transfer receipt
can be reproduced only under its original same-Moscow-day state.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import resource
from datetime import datetime,timedelta,timezone

PINS={"core_sales_private_transfer.py":"e6028f52eceb64b9f09bf91430d156353e30d0a3e8ed8738232159c6ce9ea515",
"core_network_revenue_release.py":"f7f17db665ba40dacb4ca456781f719204493ca492eeea86fee516265100a3ba",
"core_network_sales_projection.py":"cc44d401dab53df56d6f0027c741298bbe8cd62e958a668a48e1b87a5783b6e7"}
FORMAT="WOKKER_SALES_PRIVATE_REVENUE_VIEW_V1"
def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(raw):return hashlib.sha256(raw).hexdigest()
def build(read,index_pin,scope_pin,transfer_pin,now):
    import core_network_revenue_release as r
    import core_network_sales_projection as p
    import core_sales_private_transfer as t
    raw=read(t.NETWORK,"index.json",r.pin(index_pin),65536)
    ix=r.decode(raw);candidate_pin=r.pin(ix["result_sha256"])
    source=read(t.NETWORK,candidate_pin+".json",candidate_pin,8000000)
    doc=r.decode(source);observed=r.utc(doc["observed_at"])
    scope=r.decode(read("scope","scope.json",r.pin(scope_pin),65536))
    need(observed<=now)
    # #1055 recorded state can be FRESH or STALE (both possible during
    # original day). Never infer a new authority or rewrite that receipt.
    receipt=None
    for timestamp in (observed,observed+timedelta(minutes=11)):
        if timestamp>now or timestamp.astimezone(p.MSK).date()!=observed.astimezone(p.MSK).date():continue
        attempt=t.verify(read,index_pin,scope_pin,timestamp)
        if sha(r.enc(attempt))==r.pin(transfer_pin):receipt=attempt;break
    need(receipt is not None)
    card_keys=[c["key"] for c in scope["cards"]]
    result=p.map_private(source,candidate_pin,raw,index_pin,approved_cards=scope["cards"],
        authorized_keys=card_keys,requested_keys=card_keys,channel_mapping={},now=timestamp)
    need(sha(r.enc(result))==receipt["private_sales_projection_sha256"])
    names={c["key"]:c["name"] for c in scope["cards"]}
    days=[]
    for day in result["days"]:
        points=[dict(key=x["restaurant"],coverage=x["coverage"],turnover=x["preview"]["turnover"] if x["preview"] else None) for x in day["restaurants"]]
        days.append(dict(day=day["business_day"],points=points))
    return dict(format=FORMAT,source_index_sha256=index_pin,source_candidate_sha256=candidate_pin,source_scope_sha256=scope_pin,
       transfer_receipt_sha256=transfer_pin,projection_sha256=receipt["private_sales_projection_sha256"],
       observed_at=observed.isoformat(),names=names,days=days,metrics_qualified=False,publication_allowed=False,
       last_good_write_allowed=False,scope="PRIVATE_REVENUE_PREVIEW_ONLY")
def main(argv):
    need(os.geteuid()==0 and len(argv)==8 and argv[0]=="--materialize")
    _,index_pin,scope_name,scope_pin,transfer_pin,code_name,dst_name,gid_name=argv
    code=Path(code_name);need(code.is_absolute() and code.resolve()==code)
    st=code.lstat()
    need(st.st_uid==0 and stat.S_ISDIR(st.st_mode) and not st.st_mode&0o022 and {x.name for x in code.iterdir()}==set(PINS))
    for file,pin in PINS.items():
        path=code/file;st=path.lstat();need(st.st_uid==0 and stat.S_ISREG(st.st_mode) and st.st_nlink==1 and not st.st_mode&0o022 and sha(path.read_bytes())==pin)
    sys.path.insert(0,str(code))
    import core_network_revenue_release as r
    import core_sales_private_transfer as t
    scope=Path(scope_name);need(scope.parent==Path("/dev/shm"))
    root=t.ROOT;st=root.lstat();need(root.resolve()==root and st.st_uid==0 and stat.S_ISDIR(st.st_mode) and not st.st_mode&0o022)
    folders={g:t.folder(root/g) for g in (t.NETWORK,t.DIAGNOSTIC)}
    def read(group,name,pin,maximum):
        if group=="scope":return t.private(scope,pin,maximum)
        need(name==Path(name).name)
        return t.private(folders[group]/name,pin,maximum)
    gid=int(gid_name);need(0<gid<2**31)
    dst=Path(dst_name);need(dst.is_absolute() and dst.resolve()==dst and dst.parent==root)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    data=r.enc(build(read,index_pin,scope_pin,transfer_pin,datetime.now(timezone.utc)))
    # New protected directory only. No overwrite / unlink / existing source change.
    dst.mkdir(mode=0o750);os.chown(dst,0,gid);os.chmod(dst,0o750)
    fd=os.open(dst/"preview.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o440)
    with os.fdopen(fd,"wb") as w:
        os.fchown(w.fileno(),0,gid);os.fchmod(w.fileno(),0o440);w.write(data);w.flush();os.fsync(w.fileno())
    fd=os.open(dst,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
    print("SALES_PRIVATE_PREVIEW_MATERIALIZED_OFF",sha(data))
if __name__=="__main__":
    try:main(sys.argv[1:])
    except Exception:print("SALES_PRIVATE_PREVIEW_HOLD");sys.exit(78)
