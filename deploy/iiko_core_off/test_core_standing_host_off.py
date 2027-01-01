"""Offline root-host contract: exact SQL parity and bounded proof."""
import unittest
from datetime import datetime,timezone,timedelta
from copy import deepcopy
from types import SimpleNamespace
import core_standing_host_off as h
import core_automatic_runtime_off as a
import core_automatic_plan_off as p
import core_network_revenue_release as r
import test_core_automatic_runtime_off as old

class Host(old.Runtime):
    def test_exact_host_sql_parity_and_commit(self):
        sql=h.release_review_sql(r,self.commit,self.seed)
        self.assertEqual(sql,a.release_review_sql(self.commit,self.seed))
        self.assertEqual(h.inspect_sql(r,self.commit),p.inspect_sql(self.commit))
        held=dict(snapshot=self.seed["snapshot"],attempts=[{k:v for k,v in x.items() if k!="request"} for x in sorted(self.seed["attempts"],key=lambda x:x["digest"])])
        h.same_prior(r,self.seed,held)
        review=self.raw_sql(sql);self.assertEqual(self.read()["snapshot"],self.seed["snapshot"])
        applied=self.raw_sql(sql[:-len("ROLLBACK;\n")]+"COMMIT;\n");self.assertEqual(review,applied)
        self.assertEqual(self.read()["attempts"],self.seed["attempts"])
        after=self.raw_sql(r.rehold_sql(self.commit));h.compare(r,after,self.seed)
        self.assertTrue(self.read()["held"])
    def test_standing_scope_and_mount_boundaries(self):
        t=datetime.now(timezone.utc);pin="a"*64;expiry=t+timedelta(minutes=30)
        # use fixed Moscow noon to avoid midnight edge in CI
        t=t.replace(hour=9,minute=0,second=0,microsecond=0);expiry=t+timedelta(minutes=30)
        d=dict(version=1,action="CORE_STANDING_BOUNDED_REVENUE_READ_ONLY",checked_at=t.isoformat(),expires_at=expiry.isoformat(),
           owner_reference="fixture-only",scope_sha256=pin,network_index_sha256=pin,max_batches=2)
        for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted","roster_frozen","no_publication","no_metrics","no_stoplists","no_extra_history"):d[k]=True
        s={"fence_until":expiry.isoformat()}
        self.assertEqual(h.standing(r,d,s,pin,t),expiry)
        for k,v in (("max_batches",13),("no_publication",False),("unknown_external_callers_accepted",False),("network_index_sha256","b"*64)):
            with self.assertRaises(ValueError):h.standing(r,dict(d,**{k:v}),s,pin,t)
        with self.assertRaises(ValueError):h.standing(r,d,{"fence_until":t.isoformat()},pin,t)
        args=h.args_for(dict(work="/fixture",bridge="/bridge"),SimpleNamespace(SOCKET="socket"),dict(collector="sha256:fixture"),"/code","/policy","/ca","/state","/cred","/egress","fixture",pin)
        self.assertIn("none",args);self.assertIn("type=bind,src=/cred,dst=/reconciled/credentials.json,readonly",args)
        self.assertIn("type=bind,src=/policy,dst=/qualification/runtime-policy.json,readonly",args)
        self.assertNotIn("--publish",args);self.assertNotIn("--privileged",args)
        self.assertIn("--rm",args);self.assertIn("type=bind,src=/state,dst=/runtime-state",args)
if __name__=="__main__":unittest.main()
