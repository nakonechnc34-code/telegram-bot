import unittest,tempfile,os
from pathlib import Path
from datetime import datetime,timedelta,timezone
import core_sales_standing_publication_off as p
import core_sales_day_index_off as idx
import core_persistent_scoped_publisher_off as pub
import core_standing_closed_v2_transfer_off as closed
class Publisher(unittest.TestCase):
    def fixture(self,t,batch,live=False,days=None):
        names={str(i):str(i) for i in range(14)};days=days or ["2026-12-31","2027-01-01"]
        points=[]
        for i,k in enumerate(names):
            for d in days:points.append(dict(restaurant_key=k,business_day=d,coverage=dict(revenue="PRESENT" if i<11 else "UNKNOWN_NO_ROWS",hourly_checks_discount="UNKNOWN_NO_BASELINE",payment_checks="UNKNOWN_NO_BASELINE"),rows=[{"amount":"1.00"}] if i<11 else None))
        source=dict(format="WOKKER_SALES_CORE_NORMALIZED_METRIC_SOURCE_V1_PRIVATE_OFF",publication_allowed=False,metrics_qualified=False,channel_mapping_qualified=False,last_good_write_allowed=False,names=names,dates=days,points=points,present_point_days=22,unknown_point_days=6,revenue_observed_not_before=(t-timedelta(minutes=10)).isoformat(),metric_completion_observed_at=(t-timedelta(seconds=1)).isoformat(),completion_receipt_time=t.isoformat())
        review=dict(action="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY" if live else "CORE_CLOSED_COMBINED_METRIC_SOURCE_PRIVATE_ONLY",publication_allowed=False,metrics_qualified=False,attempts_total=38+batch*6,recorded_cycles=[dict(batch=batch,outcome="SUCCESS",new_attempts=6,candidate_sha256="b"*64,payment_partial_sha256="c"*64,result_sha256="d"*64)],candidate_sha256="b"*64,scope_sha256="e"*64,projection_sha256=p.sha(p.enc(source)))
        if live:review.update(root_live_ledger_sha256="f"*64,after_snapshot_sha256="1"*64,prior_cycles_sha256="2"*64,policy_sha256="3"*64)
        rv=p.sha(p.enc(review));transfer=dict(action="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF" if live else "CORE_COMBINED_METRIC_NORMALIZED_SOURCE_STAGED_OFF",projection_sha256=review["projection_sha256"],source_review_sha256=rv,candidate_sha256="b"*64,scope_sha256="e"*64,publication_allowed=False,owner_approval_reference="actual-standing-owner")
        tr=p.sha(p.enc(transfer));source.update(source_review_sha256=rv,transfer_receipt_sha256=tr,source_candidate_sha256="b"*64,source_scope_sha256="e"*64)
        stage=dict(normalized_sha256=p.sha(p.enc(source)),source_review_sha256=rv,transfer_receipt_sha256=tr,publication_allowed=False)
        return source,review,transfer,stage
    @unittest.skipUnless(os.geteuid()==0,"disposable root fixture")
    def test_closed_two_generations_cas_resume_preserves_history(self):
        time=datetime(2027,1,1,20,50,tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/"sales-core-normalized-reader-v1";target.mkdir();os.chown(target,0,pub.GID);os.chmod(target,0o750)
            vals=self.fixture(time,0);prev=p.proposed_pointer(*vals,None,None,None,"actual-standing-owner",time);g=target/prev["generation"];g.mkdir();os.chown(g,0,pub.GID);os.chmod(g,0o750)
            for n,v in zip(pub.FILES,vals):pub.write(g/n,p.enc(v),pub.GID,0o440)
            p.atomic_pointer(target,None,prev)
            archive=root/closed.SOURCE;archive.mkdir(mode=0o700);success=[];stages=[]
            for j in (0,1):
                q,r,tr,st=self.fixture(time+timedelta(minutes=20*(j+1)),j+1,False,["2027-01-01","2027-01-02"])
                r.update(generation_batch=j,final_run_attempts_total=50);q["source_review_sha256"]=p.sha(p.enc(r));tr["source_review_sha256"]=q["source_review_sha256"];q["transfer_receipt_sha256"]=p.sha(p.enc(tr));st.update(normalized_sha256=p.sha(p.enc(q)),source_review_sha256=q["source_review_sha256"],transfer_receipt_sha256=q["transfer_receipt_sha256"])
                d=archive/("generation-"+str(j));d.mkdir(mode=0o700);raw=[p.enc(v) for v in (q,r,tr,st)]
                for n,b in zip(pub.FILES,raw):pub.write(d/n,b,0,0o400)
                success.append(dict(batch=j,source_review_sha256=p.sha(raw[1]),candidate_sha256=r["candidate_sha256"],projection_sha256=r["projection_sha256"]))
                stages.append(dict(batch=j,normalized_sha256=p.sha(raw[0]),source_review_sha256=p.sha(raw[1]),transfer_receipt_sha256=p.sha(raw[2]),stage_result_sha256=p.sha(raw[3])))
            ir=p.enc(dict(action="CORE_CLOSED_COMBINED_STANDING_GENERATIONS_PRIVATE_ONLY",publication_allowed=False,metrics_qualified=False,successful_generations=success,final_run_attempts_total=50));ip=p.sha(ir)
            sr=p.enc(dict(source_index_sha256=ip,staged=stages,publication_allowed=False));sp=p.sha(sr);pub.write(archive/"source-index.json",ir,0,0o400);pub.write(archive/"stage-index.json",sr,0,0o400)
            proof,current,items=closed.collect(p,idx,pub,root,ip,sp,"actual-transfer-ref",time+timedelta(hours=1))
            self.assertEqual(len(items),2);closed.apply(p,idx,pub,root,proof,current,items[:1])
            proof,current,items=closed.collect(p,idx,pub,root,ip,sp,"actual-transfer-ref",time+timedelta(hours=1))
            self.assertEqual(len(items),1);closed.apply(p,idx,pub,root,proof,current,items)
            import json
            nxt=json.loads((target/"current.json").read_bytes());index=json.loads((target/(nxt["day_index_sha256"]+".index.json")).read_bytes())
            self.assertEqual(set(index["days"]),{"2026-12-31","2027-01-01","2027-01-02"})
            self.assertEqual(idx.selected(index,"2026-12-31","0","revenue")["latest"]["generation"],prev["generation"])
            self.assertEqual(len(closed.collect(p,idx,pub,root,ip,sp,"actual-transfer-ref",time+timedelta(hours=1))[2]),0)
if __name__=="__main__":unittest.main()
