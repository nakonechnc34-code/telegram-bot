"""Root scoped transfer of every completed #1152 archive, OFF.
No provider, DB, container, route or public switch. User-approved immutable
reader pointer updates only; preserve earlier dates and honest observation.
"""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,importlib.util,json,os,re,stat,sys
ROOT=Path("/mnt/wokker-db-secure")
SOURCE="sales-core-combined-metrics-standing-v1"
PUB_SHA="9f131048325bf90c5d529e5e3e13c9c561ee2bedcfd975e916e04504561bc39d"
IDX_SHA="70e690e5dddc7fa3403ff46d86cab18f8270fe1a34b5e4cfa7a0967504e47b5c"
HELPER_SHA="b2a4e72e4ce878ce3f5740a2a7f8ee2992d7038ee3e1e924434fe6553d1ec145"
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def load(path,pin,name):
    p=Path(path);s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o644 and sha(p.read_bytes())==pin)
    spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def collect(pub,idx,helper,root,index_pin,stage_pin,approval_ref,t):
    source=root/SOURCE;helper.directory(source,0,0o700)
    ir=helper.read(source/"source-index.json",0,0o400);sr=helper.read(source/"stage-index.json",0,0o400)
    need(sha(ir)==pub.pin(index_pin) and sha(sr)==pub.pin(stage_pin))
    i=json.loads(ir);s=json.loads(sr)
    need(pub.enc(i)==ir and pub.enc(s)==sr and i["action"]=="CORE_CLOSED_COMBINED_STANDING_GENERATIONS_PRIVATE_ONLY" and i["publication_allowed"] is i["metrics_qualified"] is False
      and s["source_index_sha256"]==index_pin and s["publication_allowed"] is False and len(s["staged"])==len(i["successful_generations"]) and 1<=len(s["staged"])<=5)
    stages=s["staged"];need([x["batch"] for x in stages]==sorted({x["batch"] for x in stages}))
    target=root/"sales-core-normalized-reader-v1";helper.directory(target,helper.GID,0o750)
    current=helper.read(target/"current.json",helper.GID,0o440,16384);prev=idx.validate_reader_pointer(json.loads(current));need(pub.enc(prev)==current)
    prevraw,prevvals=helper.four(pub,target/prev["generation"],helper.GID,0o440)
    need([sha(b) for b in prevraw]==[prev[k] for k in ("normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256")])
    prev_source,prev_review,_,_=prevvals
    if prev["format"]==idx.POINTER:
        oldidx=helper.read(target/(prev["day_index_sha256"]+".index.json"),helper.GID,0o440);need(sha(oldidx)==prev["day_index_sha256"]);index=idx.validate_index(json.loads(oldidx))
    else:need(prev["previous_generation"] is None);index=idx.advance(None,prev,prev_source)
    # Resume only after exact previous approved generation already visible;
    # all remaining sources still independently verified.
    gens=[x["normalized_sha256"] for x in stages];offset=gens.index(prev["generation"])+1 if prev["generation"] in gens else 0
    plan=[];items=[]
    for entry,ei in zip(stages,i["successful_generations"]):
        need(entry["batch"]==ei["batch"] and entry["source_review_sha256"]==ei["source_review_sha256"])
        path=source/("generation-"+str(entry["batch"]));raw,vals=helper.four(pub,path,0,0o400)
        need([sha(b) for b in raw]==[entry[k] for k in ("normalized_sha256","source_review_sha256","transfer_receipt_sha256","stage_result_sha256")])
        q,r,tr,st=vals
        need(r["action"]=="CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY" and r["generation_batch"]==entry["batch"] and r["candidate_sha256"]==ei["candidate_sha256"] and r["projection_sha256"]==ei["projection_sha256"] and r["final_run_attempts_total"]==i["final_run_attempts_total"])
        if stages.index(entry)<offset:continue
        nxt,ni=idx.build_next(prev,index,prev_source,prev_review,q,r,tr,st,approval_ref,t,require_fresh=False)
        plan.append(dict(batch=entry["batch"],previous_generation=prev["generation"],generation=nxt["generation"],pointer_sha256=sha(pub.enc(nxt)),index_sha256=nxt["day_index_sha256"],source_completed_at=q["completion_receipt_time"],present=q["present_point_days"],unknown=q["unknown_point_days"]))
        items.append((raw,nxt,ni));prev, index,prev_source,prev_review=nxt,ni,q,r
    proof=dict(format="WOKKER_CORE_CLOSED_V2_TRANSFER_REVIEW_V1",source_index_sha256=index_pin,source_stage_sha256=stage_pin,before_pointer_sha256=sha(current),approval_reference=approval_ref,planned=plan,publication_allowed=False)
    return proof,current,items
def apply(pub,idx,helper,root,proof,current,items):
    target=root/"sales-core-normalized-reader-v1"
    for raw,nxt,index in items:
        g=target/nxt["generation"];need(not os.path.lexists(g))
        g.mkdir(mode=0o750);os.chown(g,0,helper.GID);os.chmod(g,0o750)
        for n,b in zip(helper.FILES,raw):helper.write(g/n,b,helper.GID,0o440)
        helper.sync(g);helper.sync(target);f=target/(nxt["day_index_sha256"]+".index.json");need(not os.path.lexists(f))
        helper.write(f,pub.enc(index),helper.GID,0o440);helper.sync(target)
        idx.atomic_pointer_v2(target,current,nxt);current=pub.enc(nxt)
        print("CORE_CLOSED_V2_GENERATION_TRANSFERRED_NO_PUBLIC_SWITCH",nxt["generation"],nxt["day_index_sha256"],flush=True)
    return sha(current)
def main(mode,pubpath,idxpath,helperpath,index_pin,stage_pin,approval_ref,*args):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and ROOT.resolve()==ROOT and ROOT.is_mount() and len(Path("/proc/swaps").read_text().splitlines())==1 and re.fullmatch("[A-Za-z0-9_:-]{10,160}",approval_ref))
    sys.path.insert(0,str(Path(pubpath).parent));pub=load(pubpath,PUB_SHA,"verified_publication");idx=load(idxpath,IDX_SHA,"verified_dayindex");helper=load(helperpath,HELPER_SHA,"verified_reader_helper")
    proof,current,items=collect(pub,idx,helper,ROOT,index_pin,stage_pin,approval_ref,datetime.now(timezone.utc));b=pub.enc(proof)
    if mode=="--review":
        need(len(args)==1);out=Path(args[0]);need(out.parent==Path("/dev/shm"));helper.write(out,b,0,0o400)
        print("CORE_CLOSED_V2_TRANSFER_REVIEW_NO_PUBLIC_SWITCH",sha(b),len(items),flush=True);return
    need(mode=="--apply" and len(args)==2);file,pin=args;old=helper.read(Path(file),0,0o400);need(sha(old)==pin and old==b)
    print("CORE_CLOSED_V2_TRANSFER_COMPLETE_NO_PUBLIC_SWITCH",apply(pub,idx,helper,ROOT,proof,current,items),flush=True)
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("CORE_CLOSED_V2_TRANSFER_OFF")
    else:
        try:main(*sys.argv[1:])
        except BaseException:print("CORE_CLOSED_V2_TRANSFER_HOLD_NO_PUBLIC_SWITCH",flush=True);raise SystemExit(78) from None
