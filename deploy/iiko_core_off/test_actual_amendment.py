"""Fixture-only actual PG17 canonical physical amendment transaction."""
import unittest
from uuid import uuid4
import test_vault_continuation as prev
from test_qualification import query,Q
import post400_identity_diagnostic as d
import alternative_authority_review as review
import actual_alternative_authority_amendment as actual

class Cases(unittest.TestCase):
    setUpClass=classmethod(prev.Cases.setUpClass.__func__)
    setUp=prev.Cases.setUp
    envelope=prev.Cases.envelope
    assert_prior=prev.Cases.assert_prior
    load=prev.Cases.load
    run_tls=prev.Cases.run_tls
    def test_exact_reconstructed_commit_components_and_two_prior(self):
        arm=self.load()
        _,calls=self.run_tls(arm,"http400","AUTH_HTTP_400");self.assertEqual([x for x,t in calls],[d.AUTH])
        rows,before_hash=self.assert_prior(2)
        before=d.read_two_auth(prev.stack,arm.db_oid,self.old,self.fpfields,arm.prior_digest)
        facts=actual.components(prev.stack,arm.db_oid)
        newrev=str(uuid4());altfp="8"*64
        r=dict(account=self.account,original_revision=self.revision,original_credential_fingerprint=arm.fingerprint,
               alternative_credential_fingerprint=altfp)
        earlier=dict(current_snapshot_sha256=before_hash,old_prior_sha256=arm.prior_digest,new_attempt_sha256=before["new"])
        sql=review.render(self.account,self.revision,newrev,arm.fingerprint,altfp,before_hash,arm.prior_digest,before["new"],arm.db_oid).encode()
        with self.assertRaises(ValueError):actual.canonical_commit(review,sql+b"--modified",r,earlier,arm.db_oid)
        selected,commit=actual.canonical_commit(review,sql,r,earlier,arm.db_oid)
        self.assertEqual(selected,newrev);self.assertTrue(commit.endswith(b"COMMIT;\n"))
        self.assertEqual(self.assert_prior(2)[1],before_hash)
        # Explicit disposable synthetic fixture only: actual operator never
        # connects to a real ledger in CI. The COMMIT form is exactly reconstructed.
        result=prev.stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",self.account,
                          "a=1",inp=commit)
        self.assertEqual(result.strip(),b"ALTERNATIVE_SAME_ACCOUNT_PRIOR_TWO_BUCKETS_COOLDOWN_UNCHANGED_COMMIT")
        newarm=dict(self.old,revision=newrev);newfp=dict(self.fpfields,credential_fingerprint=altfp)
        after=d.read_two_auth(prev.stack,arm.db_oid,newarm,newfp,arm.prior_digest)
        self.assertEqual(actual.components(prev.stack,arm.db_oid),facts)
        self.assertEqual(after["new"],before["new"]);self.assertNotEqual(after["snapshot"],before["snapshot"])
        self.assertEqual(self.assert_prior(2)[0],rows)
        with self.assertRaises(AssertionError):
            prev.stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",self.account,"a=1",inp=commit)
        self.assertEqual(self.assert_prior(2)[1],after["snapshot"])
        print("ACTUAL_AMENDMENT_EXACT_RECONSTRUCTION_COMPONENTS_PRIOR_TWO_AND_REPLAY_HOLD_OK")
