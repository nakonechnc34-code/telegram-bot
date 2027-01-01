"""Root synthetic clean drain with completed generation and current reader CAS."""
import unittest,os,tempfile
from pathlib import Path
from datetime import datetime,timedelta,timezone
from uuid import uuid4,uuid5,NAMESPACE_URL
from copy import deepcopy
import core_network_revenue_release as r
import core_combined_standing_materializer_off as m
import core_standing_live_handoff_off as h
import core_standing_handoff_ack_off as ack
import core_sales_standing_publication_off as pub
import core_sales_day_index_off as idx
import core_persistent_scoped_publisher_off as reader
import core_persistent_successor_chain_off as chain
@unittest.skipUnless(os.geteuid()==0,"disposable root fixture")
class Completed(unittest.TestCase):
    def test_completed_history_and_pointer_survive_clean_drain(self):
        from test_core_standing_live_handoff_off import Material
        fx=Material();fx.setUp()
        now=fx.t;start=now-timedelta(minutes=20);tm=start+timedelta(minutes=1);obs=tm+timedelta(minutes=10);rt=obs+timedelta(seconds=1);complete=rt+timedelta(seconds=1);close=complete+timedelta(minutes=1)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);d=root/chain.TARGET;d.mkdir(mode=0o700)
            for name,uid,gid,mode in (("state",m.UID,m.UID,0o700),("standing-control",0,m.UID,0o750),("handoff-ack",0,m.UID,0o750),("handoff-private",0,0,0o700),("sales-core-normalized-reader-v1",0,11008,0o750)):
                x=(root if name.startswith("sales-core-") else d)/name;x.mkdir(mode=mode);os.chown(x,uid,gid);x.chmod(mode)
            def put(path,value,uid=0,gid=0,mode=0o400,ts=start):
                raw=r.enc(value) if not isinstance(value,bytes) else value;path.write_bytes(raw);os.chown(path,uid,gid);os.chmod(path,mode);os.utime(path,(ts.timestamp(),ts.timestamp()));return r.sha(raw)
            account=fx.doc["account"];revision=fx.doc["revision"];prior=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(56)],key=lambda x:x["request"])
            b=dict(account=account,revision=revision,initial_count=56,held_snapshot_sha256="b"*64,prior_rows=prior,prior_recent=[dict(count=56,completed_at=(start-timedelta(hours=2)).isoformat())])
            previous_pin="a"*64;scope="d"*64
            ca=put(d/"provider-ca.pem",b"fixture-pem",0,0,0o444)
            policy=dict(mode="CORE_COMBINED_METRICS_PERSISTENT_ACK_READ_ONLY",account=account,revision=revision,checked_at=start.isoformat(),cards=fx.cards,owner_reference="fixture-standing-owner",scope_sha256=scope,held_proof_sha256=previous_pin,initial_count=56,standing_authority=dict(active_until=None,allow_live_scoped_reader_transfer=True,scoped_reader_only=True,owner_reference="fixture-standing-owner"),max_generations=4,no_publication=True,no_retry=True,no_stoplists=True,prior_rows=prior,prior_recent=b["prior_recent"],released_snapshot_sha256="c"*64,ca_sha256=ca)
            pp=put(d/"combined-standing-policy.json",policy,m.UID,m.UID)
            it=dict(version=1,action="PERSISTENT_STANDING_NO_REPLAY",review_sha256=previous_pin,held38_proof_sha256=previous_pin,policy_sha256=pp,scope_sha256=scope,before_snapshot_sha256="b"*64,released_snapshot_sha256="c"*64,publication_allowed=False);put(d/"intent.json",it)
            put(d/"release-result.json",dict(snapshot="c"*64,held=False,attempts=m.stripped(prior)))
            state=d/"state";put(state/"owner.lock",b"",m.UID,m.UID,0o600)
            paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]];ident=r.sha(r.enc([pp,"c"*64,0,"COMBINED_METRICS_AUTH_REFRESH"]))
            reqs=[dict(ordinal=i,stage=m.PATH_STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics-refresh:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
            intent=dict(policy_sha256=pp,batch=0,before_snapshot_sha256="c"*64,requests=reqs,publication_allowed=False,metrics_qualified=False,no_retry=True);ip=r.sha(r.enc(intent))
            put(state/(ip+".intent"),dict(intent=intent,unknown_until_reconciled=True),m.UID,m.UID,0o600,tm)
            candidate=deepcopy(fx.doc);candidate.update(policy_sha256=pp,intent_sha256=ip,observed_at=obs.isoformat())
            cp=r.sha(r.enc(candidate));put(state/(cp+".candidate"),candidate,m.UID,m.UID,0o600,obs)
            part={k:deepcopy(candidate[k]) for k in ("dates","field_selection","policy_sha256","intent_sha256","account","revision","present_point_days","unknown_point_days")}
            part.update(format="CORE_COMBINED_PAYMENT_REVENUE_PARTIAL_PRIVATE_V1_NOT_PUBLISHABLE",metrics_qualified=False,publication_allowed=False,observed_at=(tm+timedelta(seconds=1)).isoformat(),days={},coverage={})
            for k,v in candidate["coverage"].items():
                part["coverage"][k]={day:cov["revenue"] for day,cov in v.items()}
                for day,cov in v.items():
                    if cov["revenue"]=="PRESENT":
                        rows=[dict(x,hour_checks=None,hour_discount=None,payment_checks=None) for x in candidate["days"][k][day]["rows"]]
                        part["days"].setdefault(k,{})[day]=dict(rows=rows,content_sha256=r.sha(r.enc(rows)))
            partpin=r.sha(r.enc(part));put(state/(partpin+".payment-partial"),part,m.UID,m.UID,0o600,tm+timedelta(seconds=2))
            rows=sorted(prior+[dict(method=x["method"],request=x["request"],digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in reqs],key=lambda x:x["request"])
            result=dict(outcome="SUCCESS",after_snapshot_sha256="e"*64,history=rows,candidate_sha256=cp,payment_partial_sha256=partpin,publication_allowed=False,metrics_qualified=False,held=False,reserved=False,failure_method=None,http_status=None)
            put(state/(ip+".result"),result,m.UID,m.UID,0o600,rt)
            ledger=dict(same=True,held=False,reserved=False,account=account,revision=revision,snapshot="e"*64,attempts=rows,checked_at_utc=complete.isoformat())
            proof,data=h.qualify_latest(m,r,policy,pp,state,ledger,complete,0)
            a=h.stage(m,r,d/"handoff-private",proof,data,policy,policy["owner_reference"]);ack.write(d/"handoff-ack",a)
            raw,vals=reader.four(pub,d/"handoff-private/generation-0",0,0o400)
            q,rv,tr,sp=vals;prev=pub._proposed_pointer(q,rv,tr,sp,None,None,None,policy["owner_reference"],complete,True,True,True)
            index=idx.advance(None,prev,q);pointer=idx.pointer_v2(prev,index)
            target=root/"sales-core-normalized-reader-v1";g=target/pointer["generation"];g.mkdir();os.chown(g,0,11008);g.chmod(0o750)
            for n,x in zip(reader.FILES,raw):reader.write(g/n,x,11008,0o440)
            reader.write(target/(pointer["day_index_sha256"]+".index.json"),pub.enc(index),11008,0o440);reader.write(target/"current.json",pub.enc(pointer),11008,0o440)
            put(d/"reader-pointer-0.json",dict(pointer_sha256=pub.sha(pub.enc(pointer)),generation=pointer["generation"],day_index_sha256=pointer["day_index_sha256"],publication_allowed=False))
            control=dict(format="WOKKER_CORE_STANDING_CONTROL_V1",policy_sha256=pp,state="DRAIN");ctrl=put(d/"standing-control/control.json",control,0,m.UID,0o440,close)
            event=dict(format="WOKKER_CORE_STANDING_CONTROL_EVENT_V1",policy_sha256=pp,old_sha256=r.sha(r.enc(dict(control,state="RUN"))),new_sha256=ctrl,approval_reference="approved-update-ref",at=close.isoformat());put(d/("control-event-"+r.sha(r.enc(event))+".json"),event,ts=close)
            put(state/"standing-stop.receipt",dict(after_snapshot_sha256="f"*64,held=True,publication_allowed=False),m.UID,m.UID,0o600,close)
            put(d/"reheld-result.json",dict(snapshot="f"*64,held=True,reserved=False,attempts=m.stripped(rows)),ts=close)
            put(d/"closed.json",dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,worker_exit=0),ts=close)
            put(d/"relay.log",("CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY\n"+"".join("CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE "+str(i)+"\n" for i in range(1,7))).encode())
            put(d/"worker.log",b"PRIVATE_COMBINED_METRICS_STAGED\nWAIT_DURABLE_COOLDOWN\nSTOP_APPROVED_UPDATE_DRAIN\n")
            rec,derived=chain.qualify(m,r,h,ack,pub,idx,reader,root,d,b,previous_pin)
            self.assertEqual((rec["initial_count"],rec["attempts_total"],derived["initial_count"]),(56,62,62));self.assertEqual(derived["prior_rows"],rows)
            self.assertEqual(derived["held_snapshot_sha256"],"f"*64);self.assertEqual(sum(x["count"] for x in derived["prior_recent"]),62)
            # No reissue after a changed/uncertain ACK or missing attempt.
            put(d/"reheld-result.json",dict(snapshot="f"*64,held=True,reserved=True,attempts=m.stripped(rows)),ts=close)
            with self.assertRaises(ValueError):chain.qualify(m,r,h,ack,pub,idx,reader,root,d,b,previous_pin)
if __name__=="__main__":unittest.main()
