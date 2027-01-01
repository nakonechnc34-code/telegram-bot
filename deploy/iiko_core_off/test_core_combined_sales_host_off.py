"""Synthetic held28 review, host SQL and scope + exact five-stream relay window."""
import unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4,uuid5,NAMESPACE_URL
import core_held28_metrics_review_off as review
import core_combined_sales_runtime_off as worker
import core_combined_sales_host_off as h
import core_combined_sales_relay_off as relay
import core_network_revenue_release as r
class Contract(unittest.TestCase):
    def setUp(self):
        self.t=datetime.now(timezone.utc);self.pin="a"*64;self.cards=[]
        for i in range(14):
            c=dict(key=str(i),name="Restaurant "+str(i),code=str(i))
            import json
            c["digest"]=r.sha(json.dumps([c["key"],c["name"],c["code"]],separators=(",",":"),ensure_ascii=False).encode());self.cards.append(c)
        self.d=dict(account=str(uuid4()),revision=str(uuid4()),network_index_sha256=self.pin,held_snapshot_sha256=self.pin)
        self.c=dict(legacy_sha="b"*40);self.ix=dict(reconciliation_index_sha256=self.pin)
        self.commit=dict(account=self.d["account"],new_revision=self.d["revision"],diagnostic_map=dict(selected=self.cards[0]),credential_fingerprint=self.pin,database_oid=5)
        self.rows=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(20)],key=lambda x:x["request"])
    def test_two_exact_prior_cycles(self):
        prior=self.rows;before=self.pin
        for batch in (0,1):
            ident=r.sha(r.enc([self.pin,before,batch]));reqs=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+ident+":"+x))) for x in r.FOUR]
            d=dict(policy_sha256=self.pin,batch=batch,before_snapshot_sha256=before,requests=reqs,publication_allowed=False,metrics_allowed=False,stoplists_allowed=False)
            doc=dict(intent=d,unknown_until_reconciled=True)
            rows=sorted(prior+[dict(**x,digest=r.sha(x["request"].encode()),lane="sales",state="complete",limited_recorded=False) for x in reqs],key=lambda x:x["request"])
            result=dict(outcome="SUCCESS",after_snapshot_sha256=r.sha(str(batch).encode()),history=rows,candidate_sha256=self.pin,publication_allowed=False,held=False,reserved=False)
            prior,before=review.cycle(r,prior,before,self.pin,batch,doc,result,r.sha(r.enc(d)),r.sha(r.enc(result)),self.pin)
            self.assertEqual(len(prior),24+batch*4)
        self.assertTrue(all(x in prior for x in self.rows))
    def test_scope_and_sql_parity(self):
        s=h.scope_record(r,self.c,self.commit,self.d,self.cards,self.ix,{},*([self.pin]*5),self.t.isoformat(),(self.t+timedelta(hours=1)).isoformat(),"fixture-owner-ref",self.pin,dict(local_extra_roots=False,checked_at=self.t.isoformat(),ca_sha256=self.pin),dict(dns_only=True,host="api-ru.iiko.services",port=443,selected_ipv4="8.8.8.8",public_ipv4=["8.8.8.8"],checked_at=self.t.isoformat()),self.t)
        s["historical_fence_sha256"]=self.pin;s["prior_held28_snapshot_sha256"]=self.pin;s["failed_zero_call_proof"]=dict(previous_action="HELD28_COMBINED_METRICS_ZERO_PROVIDER_CLOSED")
        self.assertEqual(h.validate_scope(r,s,self.c,self.d,self.cards,self.ix,{},self.pin,self.pin,self.pin,self.t),s)
        with self.assertRaises(ValueError):h.validate_scope(r,dict(s,max_calls=11),self.c,self.d,self.cards,self.ix,{},self.pin,self.pin,self.pin,self.t)
        rows=self.rows+[dict(request=str(uuid4()),digest=r.sha(("new"+str(i)).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(8)]
        seed=dict(same=True,held=True,reserved=False,account=self.d["account"],revision=self.d["revision"],snapshot=self.pin,attempts=rows)
        self.assertEqual(h.release_review_sql(r,self.commit,seed),worker.release_review_sql(self.commit,seed))
    def test_actual_argv_policy_path_matches_readonly_mount(self):
        from types import SimpleNamespace
        a=h.args_for(dict(work="/root/fixture",bridge="/root/bridge"),SimpleNamespace(SOCKET="fixture-socket"),dict(collector="sha256:fixture"),"/root/code","/root/policy","/root/ca","/root/state","/root/credential","/dev/shm/egress","fixture",self.pin)
        self.assertEqual(a[-3:],["--serve","/qualification/combined-metrics-policy.json",self.pin])
        self.assertIn("type=bind,src=/root/policy,dst=/qualification/combined-metrics-policy.json,readonly",a)
        self.assertNotIn("/qualification/runtime-policy.json",a)
    def test_zero_call_predecessor_requires_exact_held28(self):
        rows=self.rows+[dict(request=str(uuid4()),digest=r.sha(("new"+str(i)).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(8)]
        self.d["prior_rows"]=rows
        stripped=review.stripped(rows);fs=dict(action="CORE_HELD28_COMBINED_METRICS_SCOPE_V4",owner_reference="fixture",expires_at=self.t.isoformat(),max_calls=10,max_generations=2)
        docs={"intent.json":dict(action="HELD28_COMBINED_METRICS_TWO_GENERATIONS_NO_REPLAY",scope_sha256=self.pin,held28_proof_sha256=self.pin,before_snapshot_sha256=self.pin,released_snapshot_sha256="b"*64,publication_allowed=False),
          "release-result.json":dict(held=False,snapshot="b"*64,attempts=stripped),"reheld-result.json":dict(held=True,reserved=False,snapshot=self.pin,attempts=stripped),
          "closed.json":dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,worker_exit=78),
          "combined-metrics-policy.json":dict(scope_sha256=self.pin,held28_proof_sha256=self.pin,mode=h.STANDING,prior_rows=rows,released_snapshot_sha256="b"*64,max_generations=2,max_calls_per_generation=5,owner_reference="fixture",expires_at=self.t.isoformat(),no_retry=True,no_publication=True),
          "worker.log":b"CORE_COMBINED_METRICS_HOLD_NO_REPLAY\n","relay.log":b"CORE_COMBINED_PRIVATE_RELAY_READY\n"}
        self.assertTrue(h.verify_zero_metric(r,self.d,self.pin,self.pin,fs,docs))
        with self.assertRaises(ValueError):h.verify_zero_metric(r,self.d,self.pin,self.pin,fs,dict(docs,**{"relay.log":b"CORE_COMBINED_PRIVATE_STREAM_COMPLETE 1"}))
        with self.assertRaises(ValueError):h.verify_zero_metric(r,self.d,self.pin,self.pin,fs,dict(docs,**{"reheld-result.json":dict(docs["reheld-result.json"],snapshot="c"*64)}))
    def test_relay_same_bucket_600_floor_distinct_streams(self):
        w=relay.Window(2,5000)
        for t in (100,103,106,109):self.assertGreater(w.allowed(t),t)
        with self.assertRaises(ValueError):w.allowed(708)
        self.assertGreater(w.allowed(709),709)
        with self.assertRaises(ValueError):w.allowed(1308)
        for t in (1309,1312,1315,1318,1918):self.assertGreater(w.allowed(t),t)
        self.assertEqual(w.total,10)
        with self.assertRaises(ValueError):w.allowed(3000)
if __name__=="__main__":unittest.main()
