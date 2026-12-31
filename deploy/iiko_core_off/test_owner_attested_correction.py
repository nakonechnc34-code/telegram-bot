"""Synthetic PG17, distinct owner-attested correction provenance; no provider."""
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import unittest
import test_held401_review as base
import test_vault_continuation as native
import test_identity_continuation_fixture as fixture
import held401_requalification_review as held
import owner_attested_correction_off as correction

class Cases(unittest.TestCase):
    setUpClass=classmethod(base.Cases.setUpClass.__func__)
    setUp=base.Cases.setUp
    load=base.Cases.load
    run_sql=base.Cases.run_sql
    def records(self):
        proof,candidate,_,_=base.Cases.receipts(self);m=self.meta;stamp=datetime.now(timezone.utc).isoformat()
        proof=dict(proof,version=1);candidate=dict(candidate,version=1)
        a=dict(version=1,action="owner_attested_corrected_key_requalification_review",checked_at=stamp,qualification_sha256="3"*64,
            candidate_receipt_sha256="4"*64,request_index_sha256=m["request_index_sha256"],
            official_protocol_final_denial_verified=True,official_protocol_evidence_sha256="5"*64,
            owner_attested_current_key_unblocked_license_active=True,owner_attested_existing_company_key=True,
            owner_attestation_evidence_sha256="6"*64,prior_portal_key_active_until=(datetime.now(timezone.utc)+timedelta(days=365)).date().isoformat(),
            prior_portal_observation_evidence_sha256="7"*64,independent_provider_license_unblock_verified=False,official_provider_support_response_obtained=False,
            no_explicit_provider_block_observed=True,correction_only_no_new_account_no_provider=True)
        return proof,candidate,a
    def test_owner_provenance_exact_commit_fixture_only_three_immutable(self):
        m,row=self.load()
        q,c,a=self.records()
        correction.validate_records(q,c,a,"3"*64,"4"*64,m)
        newrev=str(uuid4());r=dict(new_revision=newrev);sql=held.render(m,row,c,newrev).encode()
        with self.assertRaises(ValueError):correction.commit_from_review(held,q,c,r,sql+b"-- tampered\n")
        changed=correction.commit_from_review(held,q,c,r,sql)
        self.assertIn(b"COMMIT;\n",changed)
        # Actual commit only in this disposable synthetic PG17 fixture.
        p=self.run_sql(changed.decode());self.assertEqual(p.returncode,0,p.stderr.decode())
        after=correction.read_after(held,native.stack,q,c,newrev)
        self.assertEqual(after["attempts"],row["attempts"])
        self.assertEqual(after["bucket_times"],row["bucket_times"])
        self.assertEqual(after["account_not_before_utc"],row["account_not_before_utc"])
        self.assertEqual(after["observed_at_utc"],row["observed_at_utc"])
        self.assertFalse(after["held"] or after["reserved"])
        self.assertEqual(fixture.hashes()[0],self.rows)
        self.assertEqual(correction.read_after(held,native.stack,q,c,newrev),after)
        print("OWNER_ATTESTED_FIXTURE_COMMIT_SAME_ACCOUNT_THREE_UNCERTAIN_IMMUTABLE_COOLDOWNS_OK")
    def test_no_fabricated_provider_attestation_or_explicit_block(self):
        self.load();q,c,a=self.records()
        for k in ("owner_attested_current_key_unblocked_license_active","official_protocol_final_denial_verified","no_explicit_provider_block_observed","correction_only_no_new_account_no_provider"):
            with self.assertRaises(ValueError):correction.validate_records(q,c,dict(a,**{k:False}),"3"*64,"4"*64,self.meta)
        for k in ("independent_provider_license_unblock_verified","official_provider_support_response_obtained"):
            with self.assertRaises(ValueError):correction.validate_records(q,c,dict(a,**{k:True}),"3"*64,"4"*64,self.meta)
        with self.assertRaises(ValueError):correction.validate_records(q,c,dict(a,checked_at=(datetime.now(timezone.utc)-timedelta(hours=3)).isoformat()),"3"*64,"4"*64,self.meta)
        with self.assertRaises(ValueError):correction.validate_records(q,dict(c,new_accounts=1),a,"3"*64,"4"*64,self.meta)
        print("OWNER_ATTESTED_NO_PROVIDER_PROOF_FABRICATION_EXPLICIT_BLOCK_HOLD_OK")
