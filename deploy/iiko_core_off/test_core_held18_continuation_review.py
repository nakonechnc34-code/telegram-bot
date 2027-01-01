"""Synthetic held18 chain plus exact PostgreSQL read-only inspection."""
import unittest
from copy import deepcopy
from uuid import uuid4,uuid5,NAMESPACE_URL
import core_held18_continuation_review as c
import core_network_revenue_release as r
import core_standing_host_off as h
import test_core_automatic_runtime_off as old
import test_qualification as q

class Chain(unittest.TestCase):
    def setUp(self):
        self.commit=dict(account=str(uuid4()),new_revision=str(uuid4()),credential_fingerprint="a"*64,
            company_fingerprint="b"*64,binding_sha256="c"*64,database_oid=5)
        self.cards=[dict(key="fixture",name="Fixture",code="1",digest=r.sha(r.enc(["fixture","Fixture","1"])))]
        prior=sorted([dict(digest=f"{i+1:064x}",request=str(uuid4()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(16)],key=lambda x:x["request"])
        self.held=dict(snapshot="d"*64,attempts=c.reduced(prior));self.release=dict(snapshot="e"*64,held=False,attempts=self.held["attempts"])
        self.index="f"*64;self.pp="1"*64
        self.policy=dict(version=1,mode="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY",network_index_sha256=self.index,scope_sha256="2"*64,
            account=self.commit["account"],revision=self.commit["new_revision"],credential_fingerprint=self.commit["credential_fingerprint"],
            company_fingerprint=self.commit["company_fingerprint"],binding_sha256=self.commit["binding_sha256"],database_oid=5,cards=self.cards,anchor=self.cards[0],
            released_snapshot_sha256=self.release["snapshot"],limits=list(r.LIMITS),exact_paths=list(r.FOUR),max_calls_per_batch=4,network_target_seconds=180,prior_rows=prior)
        for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_publication","no_metrics","no_stoplists","no_extra_history"):self.policy[k]=True
        seed=dict(same=True,held=True,reserved=False,account=self.commit["account"],revision=self.commit["new_revision"],snapshot=self.held["snapshot"],attempts=prior)
        sql=h.release_review_sql(r,self.commit,seed)
        self.ri=dict(version=1,action="ONE_STANDING_RELEASE_NO_REPLAY",publication_allowed=False,portal_coexistence_sha256=None,
            network_index_sha256=self.index,policy_sha256=self.pp,before_snapshot_sha256=self.held["snapshot"],released_snapshot_sha256=self.release["snapshot"],
            scope_sha256=self.policy["scope_sha256"],sql_sha256=c.sha((sql[:-len("ROLLBACK;\n")]+"COMMIT;\n").encode()))
        want=c.sha(r.enc([self.pp,self.release["snapshot"],0]));reqs=[dict(method=x,request=str(uuid5(NAMESPACE_URL,"CORE-standing:"+want+":"+x))) for x in r.FOUR]
        doc=dict(policy_sha256=self.pp,batch=0,before_snapshot_sha256=self.release["snapshot"],requests=reqs,publication_allowed=False,metrics_allowed=False,stoplists_allowed=False)
        self.intent=dict(intent=doc,unknown_until_reconciled=True);self.ih=c.sha(r.enc(doc))
        rows=sorted(prior+[dict(digest=f"{i+17:064x}",request=x["request"],method=x["method"],lane="sales",state="complete",limited_recorded=False) for i,x in enumerate(reqs[:2])],key=lambda x:x["request"])
        self.result=dict(outcome="KNOWN_5XX",after_snapshot_sha256="3"*64,history=rows,candidate_sha256=None,publication_allowed=False,held=False,reserved=False)
        self.reheld=dict(snapshot="4"*64,attempts=c.reduced(rows),held=True,reserved=False)
        self.closed=dict(version=1,held=True,ledger_stopped=True,worker_exit=None,publication_allowed=False)
    def check(self):
        return c.validate(r,h,self.commit,self.held,self.cards,self.index,self.ri,self.policy,self.pp,self.release,self.intent,self.ih,self.result,self.reheld,self.closed)
    def test_exact_history_and_known_failure(self):
        self.assertEqual(len(self.check()),18)
        self.result["outcome"]="SUCCESS"
        with self.assertRaises(ValueError):self.check()
    def test_no_extra_candidate_or_changed_old_rows(self):
        self.result["candidate_sha256"]="a"*64
        with self.assertRaises(ValueError):self.check()
        self.result["candidate_sha256"]=None
        self.result["history"][0]["digest"]="9"*64
        with self.assertRaises(ValueError):self.check()
    def test_no_reset_or_reserved_release(self):
        self.reheld["reserved"]=True
        with self.assertRaises(ValueError):self.check()
        self.reheld["reserved"]=False;self.ri["sql_sha256"]="9"*64
        with self.assertRaises(ValueError):self.check()
class DB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):old.Runtime.setUpClass()
    def sql(self,s):return old.Runtime.sql(self,s)
    def _make_arm(self,*x):return old.Runtime._make_arm(self,*x)
    def raw_sql(self,s):return old.Runtime.raw_sql(self,s)
    def read(self):return old.Runtime.read(self)
    def setUp(self):
        old.Runtime.setUp(self)
        for method in r.FOUR[:2]:
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
                    (self.account,str(uuid4()),str(uuid4()),method))
    def test_exact_held18_read_only_pg(self):
        before=self.read();self.assertEqual(len(before["attempts"]),18)
        sql=c.inspect_sql(r,self.commit,dict(snapshot=before["snapshot"]),before["attempts"])
        self.assertIn("READ ONLY",sql);self.assertNotIn("UPDATE ",sql);self.assertTrue(sql.endswith("ROLLBACK;\n"))
        out=self.raw_sql(sql);self.assertTrue(out["same"]);self.assertEqual(out["attempts"],18)
        self.assertEqual(self.read()["snapshot"],before["snapshot"])
        altered=deepcopy(before["attempts"]);altered[0]["digest"]="a"*64
        out=self.raw_sql(c.inspect_sql(r,self.commit,dict(snapshot=before["snapshot"]),altered));self.assertFalse(out["same"])
        self.assertEqual(self.read()["snapshot"],before["snapshot"])
if __name__=="__main__":unittest.main()
