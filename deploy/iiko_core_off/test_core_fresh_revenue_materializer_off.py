"""Synthetic held20 closed generation, privacy-preserving revenue projection."""
import unittest
from datetime import datetime,timezone,timedelta
from uuid import uuid4,uuid5,NAMESPACE_URL
from zoneinfo import ZoneInfo
import core_network_revenue_release as r
import core_fresh_revenue_materializer_off as m
class Fresh(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2027,1,1,17,25,tzinfo=timezone.utc);self.pin="a"*64;self.cards=[]
        for i in range(14):
            c=dict(key=str(i),name="Restaurant "+str(i),code=str(i))
            import json
            c["digest"]=r.sha(json.dumps([c["key"],c["name"],c["code"]],separators=(",",":"),ensure_ascii=False).encode());self.cards.append(c)
        self.policy=dict(account=str(uuid4()),revision=str(uuid4()),cards=self.cards)
        self.rows=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(20)],key=lambda x:x["request"])
        self.dates=["2026-12-31","2027-01-01"];self.coverage={x["key"]:{v:"PRESENT" for v in self.dates} for x in self.cards}
        self.coverage["0"][self.dates[1]]="UNKNOWN_NO_ROWS"
        row=dict(hour=12,payment="cash",amount="10.20",hour_checks=None,hour_discount=None,payment_checks=None)
        day=dict(rows=[row],content_sha256=r.sha(r.enc([row])))
        self.days={k:{d:day for d,x in ds.items() if x=="PRESENT"} for k,ds in self.coverage.items()}
        ident=r.sha(r.enc([self.pin,self.pin,0]));reqs=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+ident+":"+x))) for x in r.FOUR]
        intent=dict(policy_sha256=self.pin,batch=0,before_snapshot_sha256=self.pin,requests=reqs,publication_allowed=False,metrics_allowed=False,stoplists_allowed=False)
        self.ip=r.sha(r.enc(intent));self.intent=dict(intent=intent,unknown_until_reconciled=True)
        self.doc=dict(format="CORE_STANDING_REVENUE_PRIVATE_V1_NOT_PUBLISHABLE",policy_sha256=self.pin,intent_sha256=self.ip,account=self.policy["account"],revision=self.policy["revision"],dates=self.dates,days=self.days,coverage=self.coverage,publication_allowed=False,metrics_qualified=False)
        history=sorted(self.rows+[dict(**x,digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in reqs],key=lambda x:x["request"])
        self.result=dict(outcome="SUCCESS",after_snapshot_sha256="b"*64,history=history,candidate_sha256=r.sha(r.enc(self.doc)),publication_allowed=False,held=False,reserved=False)
    def test_exact_cycle(self):
        rows,snap,n=m.cycle(r,self.pin,self.policy,self.rows,self.pin,0,self.intent,self.ip,self.result,self.doc)
        self.assertEqual(len(rows),24);self.assertEqual(n,4)
        for k,v in (("reserved",True),("candidate_sha256",self.pin),("publication_allowed",True)):
            with self.assertRaises(ValueError):m.cycle(r,self.pin,self.policy,self.rows,self.pin,0,self.intent,self.ip,dict(self.result,**{k:v}),self.doc)
    def test_unknown_not_zero_and_fresh(self):
        data,n=m.project(r,self.doc,self.cards,self.t,self.t)
        self.assertEqual(n,27);self.assertEqual(data["days"][1]["points"][0],dict(key="0",coverage="UNKNOWN_NO_ROWS",turnover=None))
        self.assertEqual(data["days"][0]["points"][0]["turnover"],"10.20")
        with self.assertRaises(ValueError):m.project(r,self.doc,self.cards,self.t,self.t+timedelta(minutes=11))
        with self.assertRaises(ValueError):m.project(r,dict(self.doc,dates=["2026-12-30","2026-12-31"]),self.cards,self.t,self.t)
if __name__=="__main__":unittest.main()
