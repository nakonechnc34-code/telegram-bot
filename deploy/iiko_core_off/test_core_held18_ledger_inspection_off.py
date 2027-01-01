"""Offline exact ledger-only inspection contract."""
from datetime import datetime,timezone,timedelta
from copy import deepcopy
import unittest
import core_held18_ledger_inspection_off as l
import core_held18_continuation_review as h
import core_network_revenue_release as r
import test_core_held18_continuation_review as fixture
class Ledger(unittest.TestCase):
    def setUp(self):
        f=fixture.Chain();f.setUp();self.f=f
        rows=f.result["history"]
        self.d=dict(version=1,action="CORE_HELD18_CONTINUATION_REVIEW_ONLY_NO_PROVIDER",prior_count=16,new_count=2,known_failure="KNOWN_5XX",
          failure_method=r.FOUR[1],candidate_present=False,remote_fence_current=False,cooldown_exact_verified=False,
          provider_allowed=False,release_allowed=False,publication_allowed=False,prospective_paths=list(r.FOUR[:2]),
          account=f.commit["account"],revision=f.commit["new_revision"],credential_fingerprint=f.commit["credential_fingerprint"],
          database_oid=f.commit["database_oid"],prior_rows=rows,held_snapshot_sha256=f.reheld["snapshot"])
        self.sql=h.inspect_sql(r,f.commit,f.reheld,rows).encode();self.d["inspect_sql_sha256"]=l.sha(self.sql)
    def test_exact_readonly_sql_only(self):
        self.assertEqual(l.validate_review(r,h,self.d,self.sql)["account"],self.d["account"])
        with self.assertRaises(ValueError):l.validate_review(r,h,self.d,self.sql+b"COMMIT;")
        changed=deepcopy(self.d);changed["release_allowed"]=True
        with self.assertRaises(ValueError):l.validate_review(r,h,changed,self.sql)
    def test_aggregate_held18_and_cooldowns(self):
        t=datetime.now(timezone.utc);stamp=t.isoformat()
        out=dict(same=True,snapshot=self.d["held_snapshot_sha256"],attempts=18,held=True,reserved=False,observed_at_utc=stamp,
            account_not_before_utc=stamp,bucket_times=[dict(bucket=x,not_before_utc=stamp) for x in ("auth","dictionary","metadata","olap")])
        self.assertEqual(l.validate_result(self.d,out),out)
        for k,v in (("reserved",True),("held",False),("same",False),("attempts",16),("snapshot","b"*64)):
            with self.assertRaises(ValueError):l.validate_result(self.d,dict(out,**{k:v}))
    def test_new_current_portal_bound_not_old_profile(self):
        t=datetime.now(timezone.utc);current={"new-id":{"fixture":"current"}}
        z=l.check_doc("a"*64,self.d,current,t)
        self.assertEqual(z["local_portal_profile"],current);self.assertFalse(z["provider_allowed"]);self.assertFalse(z["release_allowed"])
        self.assertEqual(l.utc(z["expires_at"]),t+timedelta(minutes=5))
if __name__=="__main__":unittest.main()
