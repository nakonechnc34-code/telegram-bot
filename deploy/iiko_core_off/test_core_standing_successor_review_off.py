"""Synthetic combined metric receipt projection, no DB/provider."""
import unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4,uuid5,NAMESPACE_URL
import core_network_revenue_release as r
import core_combined_standing_materializer_off as m
import core_standing_successor_review_off as succ
class Material(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2027,1,1,18,20,tzinfo=timezone.utc);self.start=self.t-timedelta(minutes=11);self.obs=self.t-timedelta(seconds=1);self.pin="a"*64;self.cards=[]
        for i in range(14):
            c=dict(key=str(i),name="Restaurant "+str(i),code=str(i))
            import json
            c["digest"]=r.sha(json.dumps([c["key"],c["name"],c["code"]],separators=(",",":"),ensure_ascii=False).encode());self.cards.append(c)
        self.dates=["2026-12-31","2027-01-01"];self.coverage={};self.days={}
        for i,c in enumerate(self.cards):
            k=c["key"];self.coverage[k]={}
            for j,d in enumerate(self.dates):
                if i>=11:self.coverage[k][d]=dict(revenue="UNKNOWN_NO_ROWS",hourly_checks_discount="UNKNOWN_NO_BASELINE",payment_checks="UNKNOWN_NO_BASELINE");continue
                hgood=not(i==0 and j==0);pgood=hgood and not(i==0 and j==1)
                row=dict(hour=12,payment="Cash",amount="10.20",hour_checks=3 if hgood else None,hour_discount="1.00" if hgood else None,payment_checks=3 if pgood else None)
                self.days.setdefault(k,{})[d]=dict(rows=[row],content_sha256=r.sha(r.enc([row])))
                self.coverage[k][d]=dict(revenue="PRESENT",hourly_checks_discount="MATCHED_INDEPENDENT_HOURS" if hgood else "UNKNOWN_HOUR_REVENUE_MISMATCH_OR_MISSING",payment_checks="MATCHED_ALL_PAYMENT_ROWS" if pgood else "UNKNOWN_PAYMENT_OR_CHECK_MISMATCH" if hgood else "UNKNOWN_NO_BASELINE")
        self.doc=dict(format="CORE_GROUPED_COMBINED_SALES_METRICS_PRIVATE_V1_NOT_PUBLISHABLE",dates=self.dates,days=self.days,coverage=self.coverage,
          present_point_days=22,unknown_point_days=6,hourly_matched_point_days=21,payment_matched_point_days=20,payment_partial_point_days=0,all_present_metrics_matched=False,
          field_selection=dict(net="DishDiscountSumInt",checks="Receipt.Count",discount="Discount.Sum",hour="OpenHour",payment="Payment.Type",scope_mode="EXACT_NAME_AND_CODE_ECHO"),
          metrics_qualified=False,publication_allowed=False,organization_mapping_qualified=False,policy_sha256=self.pin,intent_sha256=self.pin,account=str(uuid4()),revision=str(uuid4()),observed_at=self.obs.isoformat())
    def test_coarse_filesystem_clock_not_payload_rewrite(self):
        actual=self.t+timedelta(milliseconds=5)
        self.assertEqual(m.observed_near_file(actual,self.start,self.t),actual)
        with self.assertRaises(ValueError):m.observed_near_file(self.t+timedelta(seconds=2),self.start,self.t)
    def test_exact_held38_internal_review_action(self):
        self.assertEqual(m.HELD38_ACTION,"CORE_HELD38_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE")
        self.assertNotEqual(m.HELD38_ACTION,"CORE_HELD38_EXACT_REVIEW_READY_NO_DATABASE_NO_PROVIDER")
    def test_exact_projection_and_unknown(self):
        data=m.project(r,self.doc,self.cards,self.start,self.t,self.t)
        self.assertEqual((data["present_point_days"],data["unknown_point_days"],data["hourly_matched_point_days"],data["payment_matched_point_days"]),(22,6,21,20))
        self.assertFalse(data["all_network_metrics_complete"]);self.assertFalse(data["metrics_qualified"])
        first=next(x for x in data["points"] if x["restaurant_key"]=="0" and x["business_day"]==self.dates[0]);self.assertEqual(first["rows"][0]["total_amount"],"10.20");self.assertIsNone(first["rows"][0]["iiko_hour_checks_contribution"])
        unknown=next(x for x in data["points"] if x["restaurant_key"]=="13");self.assertIsNone(unknown["rows"])
        self.assertEqual(data["revenue_observed_not_before"],self.start.isoformat())
        self.assertEqual(m.project(r,self.doc,self.cards,self.start,self.t,self.t+timedelta(minutes=11)),data)
        with self.assertRaises(ValueError):m.project(r,self.doc,self.cards,self.start,self.t,self.t-timedelta(seconds=1))
    def test_payment_mismatch_and_fake_coverage_rejected(self):
        from copy import deepcopy
        q=deepcopy(self.doc);v=q["days"]["1"][self.dates[0]];v["rows"][0]["payment_checks"]=4;v["content_sha256"]=r.sha(r.enc(v["rows"]))
        with self.assertRaises(ValueError):m.project(r,q,self.cards,self.start,self.t,self.t)
        with self.assertRaises(ValueError):m.project(r,dict(self.doc,payment_matched_point_days=21),self.cards,self.start,self.t,self.t)
    def test_partial_exact_revenue(self):
        from copy import deepcopy
        p={k:deepcopy(self.doc[k]) for k in ("dates","field_selection","policy_sha256","intent_sha256","account","revision","present_point_days","unknown_point_days")}
        p.update(format="CORE_COMBINED_PAYMENT_REVENUE_PARTIAL_PRIVATE_V1_NOT_PUBLISHABLE",metrics_qualified=False,publication_allowed=False,observed_at=self.start.isoformat(),days={},coverage={})
        for c in self.cards:
            k=c["key"];p["coverage"][k]={day:self.doc["coverage"][k][day]["revenue"] for day in self.dates}
            for day in self.dates:
                if p["coverage"][k][day]=="PRESENT":
                    rows=[dict(x,hour_checks=None,hour_discount=None,payment_checks=None) for x in self.doc["days"][k][day]["rows"]]
                    p["days"].setdefault(k,{})[day]=dict(rows=rows,content_sha256=r.sha(r.enc(rows)))
        m.check_partial(r,self.doc,p,self.cards,self.start,self.obs)
        p["days"]["1"][self.dates[0]]["rows"][0]["amount"]="99.99"
        with self.assertRaises(ValueError):m.check_partial(r,self.doc,p,self.cards,self.start,self.obs)
    @unittest.skipUnless(__import__("os").geteuid()==0,"root only disposable filesystem fixture")
    def test_two_closed_actual_shape_generations(self):
        import os,tempfile
        from pathlib import Path
        from copy import deepcopy
        now=self.t  # explicit same-Moscow-day synthetic archive, not wall-clock dependent
        base=now-timedelta(minutes=40);self.pin="a"*64
        dates=[(now.astimezone(m.MSK).date()-timedelta(days=1)).isoformat(),now.astimezone(m.MSK).date().isoformat()]
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);d=root/m.EVIDENCE;d.mkdir(mode=0o700);state=d/"state";state.mkdir(mode=0o700);os.chown(state,m.UID,m.UID)
            def put(path,value,owner=0,mode=0o400,ts=base):
                raw=r.enc(value) if not isinstance(value,bytes) else value;path.write_bytes(raw);os.chown(path,owner,owner);os.chmod(path,mode);os.utime(path,(ts.timestamp(),ts.timestamp()));return r.sha(raw)
            account=self.doc["account"];revision=self.doc["revision"];prior=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(38)],key=lambda x:x["request"])
            same=dict(account=account,revision=revision,cards=self.cards,anchor=self.cards[0],credential_fingerprint=self.pin,company_fingerprint=self.pin,binding_sha256=self.pin,database_oid=5)
            old=dict(same,action=m.HELD38_ACTION,provider_allowed=False,publication_allowed=False,prior_rows=prior,held_snapshot_sha256="b"*64,network_index_sha256=self.pin,reconciliation_index_sha256=self.pin)
            oldp=root/"held38.json";oldpin=put(oldp,old)
            scope=dict(account=account,revision=revision,cards=self.cards,owner_reference="fixture-ref",checked_at=base.isoformat(),expires_at=(now+timedelta(minutes=30)).isoformat(),portal_profile_sha256=self.pin,
                action="CORE_HELD38_COMBINED_STANDING_SCOPE_V6",max_generations=5,max_calls=30,no_publication=True,no_stoplists=True,no_retry=True,held38_review_sha256=oldpin,prior_held38_snapshot_sha256="b"*64)
            sf=root/"scope.json";sfpin=put(sf,scope)
            policy=dict(same,**{k:scope[k] for k in ("owner_reference","checked_at","expires_at","portal_profile_sha256","max_generations","no_publication","no_stoplists","no_retry")})
            policy.update(scope_sha256=sfpin,mode="CORE_COMBINED_METRICS_STANDING_REFRESH_READ_ONLY",held38_proof_sha256=oldpin,max_calls_per_generation=6,exact_paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]],exact_stages=list(m.PATH_STAGES),limits=list(r.LIMITS),prior_rows=prior,released_snapshot_sha256="c"*64)
            pp=put(d/"combined-standing-policy.json",policy,m.UID)
            it=dict(action="HELD38_COMBINED_STANDING_FIVE_GENERATIONS_NO_REPLAY",held38_proof_sha256=oldpin,scope_sha256=sfpin,policy_sha256=pp,publication_allowed=False,review_sha256=oldpin,before_snapshot_sha256="b"*64,released_snapshot_sha256="c"*64)
            ip=put(d/"intent.json",it);put(d/"release-result.json",dict(snapshot="c"*64,held=False,attempts=m.stripped(prior)))
            before="c"*64;rows=prior
            for batch in range(2):
                paths=policy["exact_paths"];ident=r.sha(r.enc([pp,before,batch,"COMBINED_METRICS_AUTH_REFRESH"]))
                reqs=[dict(ordinal=i,stage=m.PATH_STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics-refresh:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
                doc=dict(policy_sha256=pp,batch=batch,before_snapshot_sha256=before,requests=reqs,publication_allowed=False,metrics_qualified=False,no_retry=True)
                dp=r.sha(r.enc(doc));tm=base+timedelta(minutes=batch*20+1);obs=tm+timedelta(minutes=10);rt=obs+timedelta(seconds=1)
                put(state/(dp+".intent"),dict(intent=doc,unknown_until_reconciled=True),m.UID,0o600,tm)
                cand=deepcopy(self.doc);cand.update(policy_sha256=pp,intent_sha256=dp,observed_at=obs.isoformat(),dates=dates)
                cand["days"]={k:{dates[i]:deepcopy(ds[old]) for i,old in enumerate(self.dates) if old in ds} for k,ds in self.days.items()}
                cand["coverage"]={k:{dates[i]:v[old] for i,old in enumerate(self.dates)} for k,v in self.coverage.items()}
                for ds in cand["days"].values():
                    for v in ds.values():
                        for row in v["rows"]:row["hour"]=0
                        v["content_sha256"]=r.sha(r.enc(v["rows"]))
                cp=r.sha(r.enc(cand));put(state/(cp+".candidate"),cand,m.UID,0o600,obs)
                part={k:deepcopy(cand[k]) for k in ("dates","field_selection","policy_sha256","intent_sha256","account","revision","present_point_days","unknown_point_days")}
                part.update(format="CORE_COMBINED_PAYMENT_REVENUE_PARTIAL_PRIVATE_V1_NOT_PUBLISHABLE",metrics_qualified=False,publication_allowed=False,observed_at=(tm+timedelta(seconds=1)).isoformat(),days={},coverage={})
                for k,v in cand["coverage"].items():
                    part["coverage"][k]={day:cov["revenue"] for day,cov in v.items()}
                    for day,cov in v.items():
                        if cov["revenue"]=="PRESENT":
                            rr=[dict(x,hour_checks=None,hour_discount=None,payment_checks=None) for x in cand["days"][k][day]["rows"]]
                            part["days"].setdefault(k,{})[day]=dict(rows=rr,content_sha256=r.sha(r.enc(rr)))
                partpin=r.sha(r.enc(part));put(state/(partpin+".payment-partial"),part,m.UID,0o600,tm+timedelta(seconds=2))
                rows=sorted(rows+[dict(method=x["method"],request=x["request"],digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in reqs],key=lambda x:x["request"])
                before=r.sha(str(batch+1).encode());result=dict(outcome="SUCCESS",after_snapshot_sha256=before,history=rows,candidate_sha256=cp,payment_partial_sha256=partpin,publication_allowed=False,metrics_qualified=False,held=False,reserved=False,failure_method=None,http_status=None)
                put(state/(dp+".result"),result,m.UID,0o600,rt)
            hp=put(d/"reheld-result.json",dict(snapshot="d"*64,attempts=m.stripped(rows),held=True,reserved=False),ts=now)
            cl=put(d/"closed.json",dict(held=True,ledger_stopped=True,publication_allowed=False,worker_exit=None),ts=now)
            put(d/"provider-ca.pem",b"fixture");put(d/"worker.log",b"fixture")
            put(d/"relay.log",("CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY\n"+"\n".join("CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE "+str(i) for i in range(1,13))+"\n").encode())
            put(state/"owner.lock",b"fixture",m.UID,0o600)
            idx,arts=m.qualify(r,root,oldp,oldpin,sf,sfpin,ip,cl,hp,pp,now+timedelta(seconds=1))
            self.assertEqual(idx["final_run_attempts_total"],50);self.assertEqual(len(arts),2)
            self.assertEqual([x[0]["attempts_total"] for x in arts],[44,50])
            self.assertTrue(all(x[1]["unknown_point_days"]==6 for x in arts))
            v=succ.qualify(m,r,root,oldp,oldpin,sf,sfpin,ip,cl,hp,pp);self.assertEqual(v["initial_count"],50);self.assertEqual(len(v["prior_rows"]),50);self.assertEqual(sum(x["count"] for x in v["prior_recent"]),50);self.assertFalse(v["provider_allowed"])
    def test_six_distinct_ordinals(self):
        paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]];ident=r.sha(r.enc([self.pin,self.pin,0,"COMBINED_METRICS_AUTH_REFRESH"]))
        reqs=[dict(ordinal=i,stage=m.PATH_STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics-refresh:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
        intent=dict(policy_sha256=self.pin,batch=0,before_snapshot_sha256=self.pin,requests=reqs,publication_allowed=False,metrics_qualified=False,no_retry=True)
        ip=r.sha(r.enc(intent));doc=dict(self.doc,intent_sha256=ip);prior=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(38)],key=lambda x:x["request"])
        rows=sorted(prior+[dict(method=x["method"],request=x["request"],digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in reqs],key=lambda x:x["request"])
        result=dict(outcome="SUCCESS",after_snapshot_sha256="b"*64,history=rows,candidate_sha256=r.sha(r.enc(doc)),payment_partial_sha256="c"*64,publication_allowed=False,metrics_qualified=False,held=False,reserved=False,failure_method=None,http_status=None)
        policy=dict(account=doc["account"],revision=doc["revision"],max_generations=5)
        out,snap,n=m.cycle(r,self.pin,policy,prior,self.pin,0,dict(intent=intent,unknown_until_reconciled=True),ip,result,doc)
        self.assertEqual(len(out),44);self.assertEqual(n,6);self.assertNotEqual(reqs[3]["request"],reqs[4]["request"])
if __name__=="__main__":unittest.main()
