"""Synthetic exact held32 failed local metric boundary, no replay."""
import unittest
from uuid import uuid4,uuid5,NAMESPACE_URL
import core_network_revenue_release as r
import core_held32_metrics_review_off as m
class Review(unittest.TestCase):
    def test_exact_first_four_no_fifth(self):
        pin="a"*64;prior=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(28)],key=lambda x:x["request"])
        paths=[*r.FOUR,r.FOUR[-1]];ident=r.sha(r.enc([pin,pin,0,"COMBINED_METRICS"]))
        reqs=[dict(ordinal=i,stage=m.STAGES[i],method=x,request=str(uuid5(NAMESPACE_URL,"CORE-metrics:"+ident+":"+str(i)+":"+x))) for i,x in enumerate(paths)]
        intent=dict(policy_sha256=pin,batch=0,before_snapshot_sha256=pin,requests=reqs,publication_allowed=False,metrics_qualified=False,no_retry=True)
        doc=dict(intent=intent,unknown_until_reconciled=True)
        rows=sorted(prior+[dict(method=x["method"],request=x["request"],digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in reqs[:4]],key=lambda x:x["request"])
        result=dict(outcome="METRIC_SCOPE_OR_RESULT_HOLD",after_snapshot_sha256="b"*64,history=rows,candidate_sha256=None,publication_allowed=False,metrics_qualified=False,held=False,reserved=False,failure_method=r.FOUR[-1],http_status=None)
        out,_=m.cycle(r,prior,pin,pin,doc,result,r.sha(r.enc(intent)));self.assertEqual(len(out),32)
        for k,v in (("http_status",401),("candidate_sha256",pin),("held",True)):
            with self.assertRaises(ValueError):m.cycle(r,prior,pin,pin,doc,dict(result,**{k:v}),r.sha(r.enc(intent)))
if __name__=="__main__":unittest.main()
