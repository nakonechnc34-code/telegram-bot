"""Synthetic combined metric receipt projection, no DB/provider."""
import unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4,uuid5,NAMESPACE_URL
import core_network_revenue_release as r
import core_combined_refresh_materializer_off as m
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
    def test_exact_held32_internal_review_action(self):
        self.assertEqual(m.HELD32_ACTION,"CORE_HELD32_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE")
        self.assertNotEqual(m.HELD32_ACTION,"CORE_HELD32_EXACT_REVIEW_READY_NO_DATABASE_NO_PROVIDER")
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
    def test_six_distinct_ordinals(self):
        paths=[*r.FOUR,r.FOUR[0],r.FOUR[-1]];ident=r.sha(r.enc([self.pin,self.pin,0,"COMBINED_METRICS_AUTH_REFRESH"]))
        reqs=[dict(ordinal=i,stage=m.PATH_STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics-refresh:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
        intent=dict(policy_sha256=self.pin,batch=0,before_snapshot_sha256=self.pin,requests=reqs,publication_allowed=False,metrics_qualified=False,no_retry=True)
        ip=r.sha(r.enc(intent));doc=dict(self.doc,intent_sha256=ip);prior=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(32)],key=lambda x:x["request"])
        rows=sorted(prior+[dict(method=x["method"],request=x["request"],digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in reqs],key=lambda x:x["request"])
        result=dict(outcome="SUCCESS",after_snapshot_sha256="b"*64,history=rows,candidate_sha256=r.sha(r.enc(doc)),payment_partial_sha256="c"*64,publication_allowed=False,metrics_qualified=False,held=False,reserved=False,failure_method=None,http_status=None)
        policy=dict(account=doc["account"],revision=doc["revision"])
        out,snap,n=m.cycle(r,self.pin,policy,prior,self.pin,0,dict(intent=intent,unknown_until_reconciled=True),ip,result,doc)
        self.assertEqual(len(out),38);self.assertEqual(n,6);self.assertNotEqual(reqs[3]["request"],reqs[4]["request"])
if __name__=="__main__":unittest.main()
