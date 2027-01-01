"""Offline host receipt, exact scope and rollback-SQL parity."""
import unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4,uuid5,NAMESPACE_URL
import core_held20_standing_host_off as h
import core_held20_standing_runtime_off as w
import core_network_revenue_release as r

class Host(unittest.TestCase):
    def setUp(self):
        self.t=datetime.now(timezone.utc);self.pin="a"*64
        self.cards=[]
        for i in range(14):
            card=dict(key=str(i),name="Restaurant "+str(i),code=str(i))
            import json
            card["digest"]=r.sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode());self.cards.append(card)
        self.c=dict(legacy_sha="b"*40);self.d=dict(account=str(uuid4()),revision=str(uuid4()),network_index_sha256=self.pin)
        self.commit=dict(account=self.d["account"],new_revision=self.d["revision"],diagnostic_map=dict(selected=self.cards[0]))
        self.ix=dict(reconciliation_index_sha256=self.pin);self.allowed={"fixture":dict(network="none")}
        self.rows=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(18)],key=lambda x:x["request"])
    def scope(self):
        s=h.scope_record(r,self.c,self.commit,self.d,self.cards,self.ix,self.allowed,*([self.pin]*5),self.t.isoformat(),(self.t+timedelta(hours=1)).isoformat(),"fixture-owner-ref",self.pin,dict(local_extra_roots=False,checked_at=self.t.isoformat(),ca_sha256=self.pin),dict(dns_only=True,host="api-ru.iiko.services",port=443,selected_ipv4="8.8.8.8",public_ipv4=["8.8.8.8"],checked_at=self.t.isoformat()),self.t)
        s["historical_fence_sha256"]=self.pin;s["prior_zero_call_proof"]=dict(previous_action="HELD18_ZERO_CALL_LOCAL_RELEASE_REHELD");s["prior_success_proof"]=dict(previous_action="HELD20_TWO_READ_SUCCESS_CLOSED");return s
    def validate(self,s,t=None,allowed=None):
        return h.validate_scope(r,s,self.c,self.d,self.cards,self.ix,self.allowed if allowed is None else allowed,self.pin,self.pin,self.pin,t or self.t)
    def test_scope_and_expiry(self):
        s=self.scope();self.assertEqual(self.validate(s),s)
        for k,v in (("max_calls",9),("fresh_remote_dashboard_verified",True),("no_retry",False),("x",True)):
            with self.assertRaises(ValueError):self.validate(dict(s,**{k:v}))
        with self.assertRaises(ValueError):self.validate(s,self.t+timedelta(minutes=6))
        with self.assertRaises(ValueError):self.validate(s,allowed={})
    def test_previous_zero_call(self):
        rows=sorted(({k:v for k,v in x.items() if k!="request"} for x in self.rows),key=lambda x:x["digest"])
        self.d.update(held_snapshot_sha256=self.pin,prior_rows=self.rows)
        doc={"intent.json":dict(action="HELD18_TWO_READ_ONE_SHOT_NO_REPLAY",review_sha256=self.pin,before_snapshot_sha256=self.pin,released_snapshot_sha256="b"*64,publication_allowed=False),
          "release-result.json":dict(held=False,snapshot="b"*64,attempts=rows),"reheld-result.json":dict(held=True,reserved=False,snapshot=self.pin,attempts=rows),
          "closed.json":dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,diagnostic_result_present=False),"worker.log":b"","relay.log":b"CORE_TWO_READ_RELAY_READY\nCORE_HELD18_TWO_READ_HOST_HOLD_NO_REPLAY\n"}
        self.assertTrue(h.verify_zero_call(r,self.d,self.pin,doc))
        with self.assertRaises(ValueError):h.verify_zero_call(r,self.d,self.pin,dict(doc,**{"relay.log":b"CORE_TWO_READ_RELAY_COMPLETE 1"}))
        with self.assertRaises(ValueError):h.verify_zero_call(r,self.d,self.pin,dict(doc,**{"worker.log":b"x"}))
    def test_sql_parity(self):
        seed=dict(same=True,held=True,reserved=False,account=self.d["account"],revision=self.d["revision"],snapshot=self.pin,attempts=self.rows+[dict(request=str(uuid4()),digest=r.sha(("new"+str(i)).encode()),method=r.FOUR[i],lane="sales",state="complete",limited_recorded=False) for i in range(2)])
        self.commit.update(credential_fingerprint=self.pin,database_oid=5)
        self.assertEqual(h.release_review_sql(r,self.commit,seed),w.release_review_sql(self.commit,seed))
    def test_deterministic_chain(self):
        want=r.sha(r.enc([self.pin,self.pin,"HELD18_AUTH_TREE_ONE_SHOT"]))
        requests=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-held18-next:"+want+":"+x))) for x in r.FOUR[:2]]
        doc=dict(policy_sha256=self.pin,before_snapshot_sha256=self.pin,requests=requests,publication_allowed=False,metrics_allowed=False,no_retry=True,no_olap=True)
        batch=dict(intent=doc,unknown_until_reconciled=True)
        history=self.rows+[dict(**x,digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in requests]
        result=dict(outcome="KNOWN_5XX",http_status=503,method=r.FOUR[1],tree_counts=None,after_snapshot_sha256=self.pin,history=history,candidate_sha256=None,publication_allowed=False,held=False,reserved=False,provider_correlation_id=None)
        self.assertEqual(h.validate_result(r,result,batch,r.sha(r.enc(doc)),self.pin,self.pin,self.rows),2)
        for k,v in (("http_status",401),("candidate_sha256",self.pin),("method",r.FOUR[2])):
            with self.assertRaises(ValueError):h.validate_result(r,dict(result,**{k:v}),batch,r.sha(r.enc(doc)),self.pin,self.pin,self.rows)
if __name__=="__main__":unittest.main()
