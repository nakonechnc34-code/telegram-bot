#!/usr/bin/env python3
"""Root-only exact NOLOGIN transition; no module exposure.
Both independently reviewed plans are required; only selected lane approval is
required. Neither portal nor Caddy is restarted; no actual business data is read.
"""
import argparse,fcntl,hashlib,importlib.util,json,os,stat,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
BOOTFILES={"control_peer_review_off.py","control_sales_combined_restart_guard.py","combined_reader_peer_delta.py","employee_control_public_usage_exact_callable_postverify.sql","employee_control_public_usage_exact_callable_active_catalog.sql","employee_control_public_usage_exact_callable_catalog.sql","sales_full_private_peer_catalog.sql",Path(__file__).name}
def preimport():
    # Verify the protected exact source bundle before executing sibling Python.
    if os.geteuid()!=0 or HERE!=HERE.resolve():raise RuntimeError("HOLD")
    d=HERE.lstat()
    if d.st_uid!=0 or stat.S_IMODE(d.st_mode)!=0o700:raise RuntimeError("HOLD")
    def raw(p):
        fd=os.open(p,os.O_NOFOLLOW|os.O_RDONLY)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if s.st_uid!=0 or not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_mode&0o022 or not 0<s.st_size<=1000000:raise RuntimeError("HOLD")
            return f.read()
    files={f:hashlib.sha256(raw(HERE/f)).hexdigest() for f in BOOTFILES}
    actual=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if HERE==Path("/mnt/wokker-db-secure/employee-combined-peer-composed-v1"):
        expected=json.loads(raw(HERE/"transition-source.json"))["source_pin"]
    else:
        if sys.argv.count("--approved-source")!=1:raise RuntimeError("HOLD")
        expected=sys.argv[sys.argv.index("--approved-source")+1]
    if actual!=expected:raise RuntimeError("HOLD")
if __name__=="__main__":preimport()
import control_peer_review_off as review
import combined_reader_peer_delta as dual
import control_sales_combined_restart_guard as guard
STATE=guard.STATE;DROP=guard.DROP
LOCK=Path("/run/wokker-existing-android-overlay.lock")
LANES=("control","sales")
ROLE=(review.ROLE,dual.SALES_ROLE)
UID=(review.UID,dual.SALES_UID)
GID=(review.GID,dual.SALES_GID)
ACCOUNT=(review.ACCOUNT,dual.SALES_ACCOUNT)
ENV={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"}
FILES=guard.FILES
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def write(path,data,mode=0o600):
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:
        os.fchmod(w.fileno(),mode);w.write(data);w.flush();os.fsync(w.fileno())
def sync(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def replace(path,old,new):
    need(review.raw(path)==old)
    tmp=path.with_name(path.name+".next")
    write(tmp,new);os.replace(tmp,path);sync(path.parent)
def source_bundle(p,want):
    guard.protected_root(p);need(p==HERE)
    names=set(FILES)|{Path(__file__).name}
    need({x.name for x in p.iterdir()}==names)
    files={f:review.raw(p/f) for f in names}
    need(files[Path(__file__).name]==review.raw(Path(__file__).resolve()) and review.pin(want))
    need(sha(review.canon({f:sha(v) for f,v in files.items()}))==want)
    need(review.gitblob(files["control_peer_review_off.py"])=="6ef698582636590db2433ed06b434485bb010703" and review.gitblob(files["combined_reader_peer_delta.py"])=="f949f7352889296a17d65a47e4a3c9ae8c32caf3")
    need(review.gitblob(files["employee_control_public_usage_exact_callable_postverify.sql"])==review.POSTVERIFY_BLOB and review.gitblob(files["employee_control_public_usage_exact_callable_active_catalog.sql"])=="853a1331275ba4b5fc3282d793d31d8072b24f1c" and review.gitblob(files["employee_control_public_usage_exact_callable_catalog.sql"])==review.CALLABLE_BLOB and review.gitblob(files["sales_full_private_peer_catalog.sql"])==dual.SALES_CATALOG_BLOB)
    return files
def read_review(path,want):
    guard.protected_root(path)
    names={"review.json",*[x+"."+y for x in ("hba","ident","acl") for y in ("before","after")]}
    need({x.name for x in path.iterdir()}==names)
    f={n:review.raw(path/n) for n in names};r=json.loads(f["review.json"])
    need(set(r)=={"plan","plan_pin"} and review.pin(want) and r["plan_pin"]==want==sha(review.canon(r["plan"])))
    for k in ("hba","ident","acl"):
        for t in ("before","after"):need(sha(f[k+"."+t])==r["plan"][k+"_"+t])
    return r["plan"],f
def load_guest():
    need(sha(review.raw(review.GUEST))==review.GUEST_SHA and sha(review.raw(review.ANDROID))==review.ANDROID_SHA and sha(review.raw(review.UI))==review.UI_SHA)
    spec=importlib.util.spec_from_file_location("combined_guest_transition_base",review.GUEST);g=importlib.util.module_from_spec(spec);spec.loader.exec_module(g);return g
def baseline(cp,cf,sp,sf):
    g=load_guest();gq,a,aq,u,b=g.get_state();q,m,v,r,bb,st,op,p,peer,im,pub,h=b
    cid=g.profile(gq,a,aq,u,b)
    need(cp["base_guest_container_id"]==cid and cp["base_guest_plan_pin"]==gq["plan_pin"] and cp["base_guest_state_sha256"]==sha(review.raw(g.STATE/"state.json")) and cp["base_android_plan_pin"]==aq["plan_pin"] and cp["base_android_state_sha256"]==sha(review.raw(a.STATE/"state.json")) and cp["base_ui_plan_pin"]==q["plan_pin"] and cp["base_sales_plan_pin"]==r["plan_pin"] and cp["base_image_id"]==im["local_config_id"])
    need(cp["target"]==peer["plan"]["identity"] and cp["socket_identity"]==peer["plan"]["socket_identity"] and a.raw(DROP,0o644)==g.DROP_BODY)
    before=tuple(cf[x+".before"] for x in ("hba","ident","acl"));need(before==tuple(sf[x+".before"] for x in ("hba","ident","acl")))
    ca=tuple(cf[x+".after"] for x in ("hba","ident","acl"));sa=tuple(sf[x+".after"] for x in ("hba","ident","acl"))
    dual.validate_reviews(cp,sp,before,p.HBA_PREFIX,h.PREFIX,ca,sa)
    need((p.config(p.HBA)[0],p.config(p.IDENT)[0],guard.actual_acl(p,cp["socket_identity"]))==before)
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename IN ('"+review.ROLE+"','"+dual.SALES_ROLE+"');")=="0")
    return g,gq,a,aq,u,b,before,ca,sa,cid
def stage(args):
    need(not os.path.lexists(STATE))
    files=source_bundle(Path(args.source_dir),args.approved_source)
    cp,cf=read_review(Path(args.control_review),args.control_plan);sp,sf=read_review(Path(args.sales_review),args.sales_plan)
    g,gq,a,aq,u,b,base,ca,sa,cid=baseline(cp,cf,sp,sf)
    q,m,v,r,bb,st,op,p,peer,im,pub,h=b
    approval=approval_pin(args.lane,args.approved_plan,args.approval_ref)
    need(args.approved_plan==dict(control=args.control_plan,sales=args.sales_plan)[args.lane])
    need(approval not in (gq["approval_pin"],aq["approval_pin"],q["approval_pin"],r["approval_pin"],args.control_plan,args.sales_plan))
    # Verify both catalogs BEFORE installing any new state or drop.
    need(p.pg(files["employee_control_public_usage_exact_callable_postverify.sql"].decode())=="CONTROL_NOLOGIN_CATALOG_OK_HOLD_RUNTIME|t|t|t|t|t|t|"+cp["view_digest"])
    need(p.pg(files["employee_control_public_usage_exact_callable_catalog.sql"].decode()).splitlines()[-1]=="t|t|0|4|16|"+cp["routine_digest"]+"|0|t")
    dual.verify_sales_catalog(p.pg,files["sales_full_private_peer_catalog.sql"],sp,False)
    STATE.mkdir(mode=0o700);guard.protected_root(STATE)
    for n,z in files.items():write(STATE/n,z,0o444)
    for n,raw in zip(("hba","ident","acl"),base):write(STATE/(n+".before"),raw)
    for lane,rf,after in (("control",cf,ca),("sales",sf,sa)):
        write(STATE/(lane+"-review.json"),rf["review.json"])
        for n,raw in zip(("hba","ident","acl"),after):write(STATE/(lane+"-"+n+".after"),raw)
    state=dict(format="WOKKER_COMBINED_READER_RESTART_GUEST_WEB_V1",control_plan_pin=args.control_plan,sales_plan_pin=args.sales_plan,control_approval_pin=None,sales_approval_pin=None,source_sha256={f:sha(files[f]) for f in FILES},old_drop_sha256=sha(g.DROP_BODY),new_drop_sha256=sha(guard.DROP_BODY),public_routes_changed=False,business_writes=False,provider_calls=False)
    state[args.lane+"_approval_pin"]=approval
    write(STATE/"combined-state.json",review.canon(state));write(STATE/"transition-source.json",review.canon({"source_pin":args.approved_source}));sync(STATE);sync(STATE.parent)
    u.replace_drop(g.DROP_BODY,guard.DROP_BODY);bb.command(["systemctl","daemon-reload"])
    c=guard.native_state();need(c[-1]==("BASELINE","BASELINE") and c[0].profile(*c[1:6])==cid)
    return c
def approval_pin(lane,plan,ref):
    need(lane in LANES and review.pin(plan) and review.pin(ref) and plan!=ref)
    return sha(review.canon({"lane":lane,"plan_pin":plan,"approval_ref":ref,"purpose":"PRIVATE_PEER_TECHNICAL_ONLY"}))
def stage_number(phase):
    need(phase in dual.NAMES);return dual.NAMES.index(phase)
def steps(pair,index,target):
    need(type(index)is int and index in (0,1) and target in (0,3))
    c=list(pair);need(len(c)==2 and all(type(x)is int and 0<=x<=3 for x in c))
    out=[]
    while c[index]!=target:
        old=tuple(c);direction=1 if c[index]<target else -1;c[index]+=direction
        part=({1:"ident",2:"hba",3:"acl"}[c[index]] if direction==1 else {0:"ident",1:"hba",2:"acl"}[c[index]])
        out.append((part,old,tuple(c)))
    return out
def context():
    c=guard.native_state();return c,c[5][7],c[5][11],c[5][6]
def change_acl(p,plan,old,new):
    need(guard.actual_acl(p,plan["socket_identity"])==old)
    fd=os.open(p.SOCKET,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        s=os.fstat(fd);d=plan["socket_identity"]
        need((s.st_dev,s.st_ino,s.st_uid,s.st_gid)==(d["dir_device"],d["dir_inode"],d["dir_uid"],d["dir_gid"]) and os.getxattr(fd,p.ACL_XATTR)==old)
        os.setxattr(fd,p.ACL_XATTR,new);need(os.getxattr(fd,p.ACL_XATTR)==new)
    finally:os.close(fd)
    need(guard.actual_acl(p,plan["socket_identity"])==new)
def change_config(p,path,old,new):
    raw,meta=p.config(path);need(raw==old);p.atomic(path,old,new,meta)
def transition(lane,target):
    idx=LANES.index(lane);c,p,h,op=context()
    q,cp,sp,base,ca,sa=guard.load_state()
    need(q[lane+"_approval_pin"] is not None)
    selected=c[-1][idx];need(selected in dual.NAMES)
    # The other module may already have a durable LOGIN; its phase stays exact.
    pair=tuple(3 if x=="PRIVATE_LOGIN" else stage_number(x) for x in c[-1]);other=c[-1][1-idx]
    cid=c[0].profile(*c[1:6]);plan=(cp,sp)[idx]
    need(p.pg("SELECT count(*) FROM pg_stat_activity WHERE usename='"+ROLE[idx]+"';")=="0")
    for part,old,new in steps(pair,idx,target):
        before=dual.candidate(base,p.HBA_PREFIX,h.PREFIX,*old);after=dual.candidate(base,p.HBA_PREFIX,h.PREFIX,*new)
        field={"hba":0,"ident":1,"acl":2}[part]
        need(sum(a!=b for a,b in zip(before,after))==1)
        if part=="acl":change_acl(p,plan,before[field],after[field])
        else:change_config(p,p.HBA if part=="hba" else p.IDENT,before[field],after[field])
        z,_,_,_=context();need(z[-1][idx]==dual.NAMES[new[idx]] and z[-1][1-idx]==other)
    p.reload();z,_,_,_=context()
    need(z[-1][idx]==dual.NAMES[target] and z[-1][1-idx]==other and z[0].profile(*z[1:6])==cid)
    return z
def approve_existing(args):
    c,p,h,op=context();q,*_=guard.load_state()
    key=args.lane+"_approval_pin";want=approval_pin(args.lane,args.approved_plan,args.approval_ref)
    need(q[args.lane+"_plan_pin"]==args.approved_plan and c[-1][LANES.index(args.lane)]=="BASELINE")
    if q[key] is not None:need(q[key]==want);return
    old=review.raw(STATE/"combined-state.json");q[key]=want;replace(STATE/"combined-state.json",old,review.canon(q));context()
def rollback(args):
    need(HERE==STATE)
    q,cp,sp,base0,ca,sa=guard.load_state()
    g=load_guest()
    if review.raw(DROP)==g.DROP_BODY:
        gq,a,aq,u,b=g.get_state();g.profile(gq,a,aq,u,b)
        p=b[7];need((p.config(p.HBA)[0],p.config(p.IDENT)[0],guard.actual_acl(p,cp["socket_identity"]))==base0)
        need(q[args.lane+"_plan_pin"]==args.approved_plan and review.pin(args.approval_ref) and args.approved_rollback)
        print("COMBINED_READER_ROLLBACK_ALREADY_BASELINE",flush=True);return
    c,p,h,op=context();q,*_=guard.load_state()
    need(q[args.lane+"_plan_pin"]==args.approved_plan and review.pin(args.approval_ref) and args.approved_rollback)
    need(q[args.lane+"_approval_pin"] is not None)
    z=transition(args.lane,0)
    if z[-1]==("BASELINE","BASELINE"):
        g,gq,a,aq,u,b,_=z;bb=b[4]
        u.replace_drop(guard.DROP_BODY,g.DROP_BODY);bb.command(["systemctl","daemon-reload"])
        gg,aa,aaa,uu,base=g.get_state();g.profile(gg,aa,aaa,uu,base)
    print("COMBINED_READER_SELECTED_LANE_ROLLBACK_NO_PUBLIC_CHANGE",args.lane,flush=True)
def apply(args):
    need(args.lane in LANES and review.pin(args.approved_plan) and review.pin(args.approval_ref))
    if not STATE.exists():
        need(args.source_dir and args.approved_source and args.control_review and args.sales_review and args.control_plan and args.sales_plan);stage(args)
    else:
        need(HERE==STATE);approve_existing(args)
    try:transition(args.lane,3)
    except BaseException:
        # Exact guarded reverse only; never revert other lane or broader grants.
        transition(args.lane,0);raise
    print("COMBINED_READER_SELECTED_LANE_ACL_STAGED_NOLOGIN_PUBLIC_UNCHANGED",args.lane,flush=True)
def main():
    need(os.geteuid()==0)
    a=argparse.ArgumentParser();a.add_argument("mode",choices=["apply-nologin","rollback"]);a.add_argument("--lane",choices=LANES,required=True)
    for k in ("source-dir","approved-source","control-review","sales-review","control-plan","sales-plan"):a.add_argument("--"+k)
    a.add_argument("--approved-plan",required=True);a.add_argument("--approval-ref",required=True);a.add_argument("--approved-rollback",action="store_true");args=a.parse_args()
    fd=os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd);need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o600);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.mode=="apply-nologin":need(not args.approved_rollback);apply(args)
        else:rollback(args)
    finally:os.close(fd)
if __name__=="__main__":
    try:main()
    except BaseException:print("HOLD_COMBINED_READER_TRANSITION",flush=True);raise SystemExit(78) from None
