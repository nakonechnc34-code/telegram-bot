"""Fixture-only actual PG17 review rollback and synthetic commit parity.
Never executes on actual dedicated ledger or provider.
"""
import unittest
from uuid import uuid4
import test_vault_continuation as prev
from test_qualification import query,Q
import post400_identity_diagnostic as d
import alternative_authority_review as amend

class Cases(unittest.TestCase):
    setUpClass=classmethod(prev.Cases.setUpClass.__func__)
    setUp=prev.Cases.setUp
    envelope=prev.Cases.envelope
    assert_prior=prev.Cases.assert_prior
    load=prev.Cases.load
    run_tls=prev.Cases.run_tls
    def test_same_account_only_review_rollback_and_synthetic_commit_parity(self):
        arm=self.load()
        _,calls=self.run_tls(arm,"http400","AUTH_HTTP_400")
        self.assertEqual([x for x,t in calls],[d.AUTH])
        rows,before=self.assert_prior(2)
        q=d.read_two_auth(prev.stack,arm.db_oid,self.old,self.fpfields,arm.prior_digest)
        newrev=str(uuid4());newfp="8"*64
        old_account=query("SELECT to_jsonb(a)-'revision'-'credential_fingerprint' FROM "+Q+"account a")
        methods=query("SELECT to_jsonb(m) FROM "+Q+"method m ORDER BY bucket")
        def plan(snapshot):
            return amend.render(self.account,self.revision,newrev,arm.fingerprint,newfp,snapshot,
                      arm.prior_digest,q["new"],arm.db_oid)
        review=plan(before)
        self.assertTrue(review.endswith("ROLLBACK;\n"))
        result=prev.stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",arm.scope.account,
                          "a=1",inp=review.encode())
        self.assertEqual(result.strip(),b"ALTERNATIVE_SAME_ACCOUNT_PRIOR_TWO_BUCKETS_COOLDOWN_UNCHANGED_ROLLBACK")
        self.assertEqual(self.assert_prior(2)[1],before)
        self.assertEqual(query("SELECT revision::text,credential_fingerprint FROM "+Q+"account"),[(self.revision,arm.fingerprint)])
        with self.assertRaises(AssertionError):
            prev.stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",arm.scope.account,
                       "a=1",inp=plan("a"*64).encode())
        self.assertEqual(self.assert_prior(2)[1],before)
        # Explicit fixture-only COMMIT validates both row hashes and cooldown;
        # actual operator never emits this text and does not connect to PG.
        synthetic_commit=review[:-len("ROLLBACK;\n")]+"COMMIT;\n"
        prev.stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",arm.scope.account,
                   "a=1",inp=synthetic_commit.encode())
        rows_after,after=self.assert_prior(2)
        self.assertEqual(rows_after,rows);self.assertNotEqual(before,after)
        self.assertEqual(query("SELECT revision::text,credential_fingerprint FROM "+Q+"account"),[(newrev,newfp)])
        self.assertEqual(query("SELECT to_jsonb(a)-'revision'-'credential_fingerprint' FROM "+Q+"account a"),old_account)
        self.assertEqual(query("SELECT to_jsonb(m) FROM "+Q+"method m ORDER BY bucket"),methods)
        print("ALTERNATIVE_SAME_ACCOUNT_ONLY_AMENDMENT_ROLLBACK_AND_SYNTHETIC_COMMIT_PRIOR_TWO_COOLDOWN_PARITY_OK",flush=True)
