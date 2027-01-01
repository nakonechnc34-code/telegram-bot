"""Root-read-only closed persistent successor chain, no provider replay.
Every request, prior generation, ACK, immutable reader publication and closed
ledger snapshot must match. Only a clean approved DRAIN can advance history.
"""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import os,json,stat,re,hashlib
TARGET="iiko-core-persistent-standing-evidence-v1"
UID=10011
GID=11008
def need(v):
    if not v:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def directory(p,uid,gid,mode):
    s=p.lstat();need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==uid and s.st_gid==gid and stat.S_IMODE(s.st_mode)==mode)
def read(m,p,owner=0,mode=0o400,limit=1000000):
    raw,t=m.read(p,owner,(mode,),limit);return raw,t
def doc(m,r,p,owner=0,mode=0o400,limit=1000000):
    raw,t=read(m,p,owner,mode,limit);q=r.decode(raw);need(r.enc(q)==raw);return q,raw,t
def exact_names(p,names):need({x.name for x in p.iterdir()}==set(names))
def qualify(m,r,h,ack,pub,idx,reader,root,path,base,previous_review_pin,require_current=True):
    """Pure file qualification of exactly one clean, previously live run.
    The actual successor host rechecks held PG snapshot before any release.
    """
    root=Path(root);path=Path(path);directory(path,0,0,0o700);need(path.parent==root)
    i,ir,_=doc(m,r,path/"intent.json");p,pr,_=doc(m,r,path/"combined-standing-policy.json",UID)
    rel,lr,_=doc(m,r,path/"release-result.json");held,hr,_=doc(m,r,path/"reheld-result.json");closed,cr,ct=doc(m,r,path/"closed.json")
    pp=sha(pr);archive=TARGET+"-completed-"+sha(ir)[:16];need(path.name in (TARGET,archive))
    need(i["version"]==1 and i["action"]=="PERSISTENT_STANDING_NO_REPLAY" and i["review_sha256"]==i["held38_proof_sha256"]==r.pin(previous_review_pin)
      and i["before_snapshot_sha256"]==base["held_snapshot_sha256"] and i["released_snapshot_sha256"]==rel["snapshot"]==p["released_snapshot_sha256"]
      and i["policy_sha256"]==pp and i["scope_sha256"]==p["scope_sha256"] and p["held_proof_sha256"]==previous_review_pin and i["publication_allowed"] is False
      and p["initial_count"]==base["initial_count"]==len(base["prior_rows"]) and p["prior_rows"]==base["prior_rows"] and p["account"]==base["account"] and p["revision"]==base["revision"]
      and p["prior_recent"]==base["prior_recent"] and p["mode"]=="CORE_COMBINED_METRICS_PERSISTENT_ACK_READ_ONLY" and p["standing_authority"]["allow_live_scoped_reader_transfer"] is True)
    need(rel["held"] is False and rel["attempts"]==m.stripped(base["prior_rows"]) and held["held"] is True and held["reserved"] is False
      and closed==dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,worker_exit=0))
    ca,_=read(m,path/"provider-ca.pem",0,0o444,2000000);need(sha(ca)==p["ca_sha256"])
    state=path/"state";ackdir=path/"handoff-ack";out=path/"handoff-private";control=path/"standing-control"
    directory(state,UID,UID,0o700);directory(ackdir,0,UID,0o750);directory(out,0,0,0o700);directory(control,0,UID,0o750)
    owner=state/"owner.lock";st=owner.lstat();need(owner.resolve()==owner and stat.S_ISREG(st.st_mode) and st.st_uid==UID and stat.S_IMODE(st.st_mode)==0o600 and st.st_nlink==1 and st.st_size==0)
    import fcntl
    fd=os.open(owner,os.O_RDONLY|os.O_NOFOLLOW)
    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    finally:os.close(fd)
    stop,sr,_=doc(m,r,state/"standing-stop.receipt",UID,0o600);need(stop==dict(after_snapshot_sha256=held["snapshot"],held=True,publication_allowed=False))
    cq,controlraw,_=doc(m,r,control/"control.json",0,0o440,4096);need(cq==dict(format="WOKKER_CORE_STANDING_CONTROL_V1",policy_sha256=pp,state="DRAIN"));need((control/"control.json").stat().st_gid==UID)
    exact_names(control,{"control.json"})
    events=list(path.glob("control-event-*.json"));need(len(events)==1)
    event,er,_=doc(m,r,events[0]);need(events[0].name=="control-event-"+sha(er)+".json" and event["format"]=="WOKKER_CORE_STANDING_CONTROL_EVENT_V1" and event["policy_sha256"]==pp
      and event["old_sha256"]==sha(r.enc(dict(cq,state="RUN"))) and event["new_sha256"]==sha(controlraw) and re.fullmatch("[A-Za-z0-9_:-]{10,160}",event["approval_reference"]) and r.utc(event["at"])<=ct)
    ents=[]
    for f in state.glob("*.intent"):
        q,b,t=doc(m,r,f,UID,0o600);ents.append((q["intent"]["batch"],f,q,b,t))
    ents.sort(key=lambda x:x[0]);n=len(ents)
    need(1<=n<=p["max_generations"]<=166 and [x[0] for x in ents]==list(range(n)) and {f.stem for f in state.glob("*.result")}=={x[1].stem for x in ents})
    exact_names(ackdir,{"generation-"+str(j)+".ack" for j in range(n)});exact_names(out,{"generation-"+str(j) for j in range(n)})
    expected_top={"intent.json","combined-standing-policy.json","provider-ca.pem","release-result.json","reheld-result.json","closed.json","worker.log","relay.log","state","standing-control","handoff-ack","handoff-private",events[0].name}|{"reader-pointer-"+str(j)+".json" for j in range(n)}
    exact_names(path,expected_top)
    before=p["released_snapshot_sha256"];prior=m.exact_rows(r,p["prior_rows"],p["initial_count"]);records=[];recent=list(p["prior_recent"]);allstate={"owner.lock","standing-stop.receipt"};pins={}
    target=root/"sales-core-normalized-reader-v1";reader.directory(target,GID,0o750)
    for batch,f,intent,ib,tm in ents:
        result,rb,rt=doc(m,r,state/(f.stem+".result"),UID,0o600);need(r.utc(p["checked_at"])<=tm<=rt<=ct)
        cp=r.pin(result["candidate_sha256"]);candidate,cb,candtime=doc(m,r,state/(cp+".candidate"),UID,0o600,8000000);need(sha(cb)==cp and tm<=candtime<=rt)
        partpin=r.pin(result["payment_partial_sha256"]);part,pb,pt=doc(m,r,state/(partpin+".payment-partial"),UID,0o600,8000000);need(sha(pb)==partpin and tm<=pt<=candtime)
        m.check_partial(r,candidate,part,p["cards"],tm,pt)
        prior,before=h.cycle(m,r,p,pp,prior,before,batch,intent,f.stem,result,candidate)
        rec=dict(batch=batch,intent_sha256=f.stem,result_sha256=sha(rb),outcome="SUCCESS",new_attempts=6,candidate_sha256=cp,payment_partial_sha256=partpin)
        gn="generation-"+str(batch);g=out/gn;directory(g,0,0,0o700);exact_names(g,reader.FILES)
        raw,vals=reader.four(pub,g,0,0o400);q,review,transfer,stage=vals
        proofpin=sha(raw[1]);tp=sha(raw[2]);np=sha(raw[0]);stagepin=sha(raw[3])
        need(review["action"]=="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY" and review["generation_batch"]==batch and review["policy_sha256"]==pp and review["scope_sha256"]==p["scope_sha256"]
          and review["recorded_cycles"]==[rec] and review["prior_cycles_sha256"]==sha(r.enc(records)) and review["candidate_sha256"]==cp and review["after_snapshot_sha256"]==before and review["attempts_total"]==len(prior)
          and review["publication_allowed"] is review["metrics_qualified"] is False and r.pin(review["root_live_ledger_sha256"]))
        complete=r.utc(q["completion_receipt_time"]);need(r.utc(candidate["observed_at"])<=rt<=complete+m.CLOCK_SLACK and complete<=ct)
        projected=m.project(r,candidate,p["cards"],tm,complete,ct)
        need(review["projection_sha256"]==sha(r.enc(projected)) and q==dict(projected,source_review_sha256=proofpin,transfer_receipt_sha256=tp,source_candidate_sha256=cp,source_scope_sha256=p["scope_sha256"]))
        need(transfer==dict(version=1,action="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF",source_review_sha256=proofpin,scope_sha256=p["scope_sha256"],candidate_sha256=cp,projection_sha256=review["projection_sha256"],owner_approval_reference=p["owner_reference"],publication_allowed=False,metrics_qualified=False)
          and stage==dict(normalized_sha256=np,transfer_receipt_sha256=tp,source_review_sha256=proofpin,publication_allowed=False))
        ackfile=ackdir/(gn+".ack");a,ab,_=doc(m,r,ackfile,0,0o440,4096);need(ackfile.stat().st_gid==UID and a==ack.validate(a,batch,sha(rb))==dict(batch=batch,result_sha256=sha(rb),source_review_sha256=proofpin,normalized_sha256=np,stage_result_sha256=stagepin,publication_allowed=False))
        pointer,pointerraw,_=doc(m,r,path/("reader-pointer-"+str(batch)+".json"));need(set(pointer)=={"pointer_sha256","generation","day_index_sha256","publication_allowed"} and pointer["generation"]==np and pointer["publication_allowed"] is False)
        rr,_=reader.four(pub,target/np,GID,0o440);need(rr==raw)
        indexraw=reader.read(target/(r.pin(pointer["day_index_sha256"])+".index.json"),GID,0o440);need(sha(indexraw)==pointer["day_index_sha256"]);idx.validate_index(r.decode(indexraw));r.pin(pointer["pointer_sha256"])
        if batch==n-1 and require_current:
            current=reader.read(target/"current.json",GID,0o440,16384);cpointer=idx.validate_reader_pointer(r.decode(current));need(sha(current)==pointer["pointer_sha256"] and cpointer["generation"]==np and cpointer["day_index_sha256"]==pointer["day_index_sha256"])
        pins[gn]=dict(result_sha256=sha(rb),candidate_sha256=cp,payment_partial_sha256=partpin,ack_sha256=sha(ab),source_review_sha256=proofpin,normalized_sha256=np,reader_pointer_receipt_sha256=sha(pointerraw))
        recent.append(dict(count=6,completed_at=complete.isoformat()));records.append(rec);allstate.update({f.name,f.stem+".result",cp+".candidate",partpin+".payment-partial"})
    exact_names(state,allstate);need(held["attempts"]==m.stripped(prior) and len(prior)==base["initial_count"]+6*n and r.pin(held["snapshot"]))
    relay,_,=read(m,path/"relay.log",limit=65536);lines=relay.decode("ascii").splitlines();need(lines==["CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY"]+["CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE "+str(i) for i in range(1,6*n+1)])
    worker,_=read(m,path/"worker.log",limit=65536);wl=worker.decode("ascii").splitlines();need(wl[-1]=="STOP_APPROVED_UPDATE_DRAIN" and wl.count("PRIVATE_COMBINED_METRICS_STAGED")==n)
    receipt=dict(format="WOKKER_PERSISTENT_COMPLETED_SUCCESSOR_V1",archive_name=archive,previous_review_sha256=previous_review_pin,original_intent_sha256=sha(ir),policy_sha256=pp,release_sha256=sha(lr),reheld_sha256=sha(hr),closed_sha256=sha(cr),
      drain_event_sha256=sha(er),worker_stop_sha256=sha(sr),relay_sha256=sha(relay),worker_sha256=sha(worker),generation_pins=pins,initial_count=base["initial_count"],attempts_total=len(prior),held_snapshot_sha256=held["snapshot"],publication_allowed=False)
    derived=dict(base,prior_rows=prior,prior_recent=recent,initial_count=len(prior),held_snapshot_sha256=held["snapshot"])
    return receipt,derived
