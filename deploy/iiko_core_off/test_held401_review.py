"""Actual dedicated synthetic PG17 held 401 state; no provider call."""
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import subprocess as sp
import unittest

import test_identity_continuation_fixture as fixture
import test_vault_continuation as native
from test_qualification import query,Q,SOCKET,PORT,DB
import held401_requalification_review as held

class Cases(unittest.TestCase):
    setUpClass=classmethod(fixture.Cases.setUpClass.__func__)
    setUp=fixture.Cases.setUp
    def load(self):
        query("INSERT INTO "+Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
            (self.account,str(uuid4()),str(uuid4()),held.AUTH))
        request,owner=str(uuid4()),str(uuid4())
        query("INSERT INTO "+Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'uncertain')",
            (self.account,request,owner,held.AUTH))
        query("UPDATE "+Q+"account SET held=true,owner=%s,request=%s,lease_until=clock_timestamp()-interval '1 minute' WHERE account=%s",
              (owner,request,self.account))
        rows,snapshot=fixture.hashes()
        prior=sorted(r[0] for r in rows);third,=([r[0] for r in rows if r[3]=="uncertain"])
        oid=query("SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0]
        self.meta=dict(account=self.account,revision=self.revision,old_credential_fingerprint=self.fp,old_company_fingerprint=self.company_fp,
            binding_sha256="b"*64,prior_attempt_sha256s=prior,uncertain_third_attempt_sha256=third,ledger_snapshot_sha256=snapshot,
            database_oid=oid,request_index_sha256="1"*64,authority_index_sha256="2"*64,provider_correlation_sha256=None,
            account_not_before_utc=query("SELECT not_before::text FROM "+Q+"account")[0][0],
            auth_not_before_utc=query("SELECT not_before::text FROM "+Q+"method WHERE bucket='auth'")[0][0])
        self.rows=rows
        self.row=held.read_ledger(native.stack,self.meta)
        return self.meta,self.row
    def receipts(self):
        m=self.meta;stamp=datetime.now(timezone.utc).isoformat()
        proof=dict(classification="LOCAL_HELD_RESERVATION_EXPIRED_PROVIDER_AUTHORITY_STILL_HOLD",readonly=True,local_no_running_containers=True,
            release_allowed=False,provider_no_pending_verified=False,provider_license_verified=False,checked_at=stamp,meta=m,ledger=self.row)
        candidate=dict(action="owner_sealed_corrected_credential_candidate_off",active=False,provider_calls=0,db_writes=0,grants_amended=0,new_accounts=0,
             same_logical_company_owner_attested=True,company_key_bytes_corrected=True,account=m["account"],revision=m["revision"],
             old_alternative_credential_fingerprint=m["old_credential_fingerprint"],old_company_fingerprint=m["old_company_fingerprint"],
             binding_sha256=m["binding_sha256"],prior_attempt_sha256s=m["prior_attempt_sha256s"],uncertain_third_attempt_sha256=m["uncertain_third_attempt_sha256"],
             ledger_snapshot_sha256=m["ledger_snapshot_sha256"],held=True,reserved=True,request_index_sha256=m["request_index_sha256"],
             amendment_index_sha256=m["authority_index_sha256"],account_not_before_utc=m["account_not_before_utc"],auth_not_before_utc=m["auth_not_before_utc"],
             new_company_fingerprint="e"*64,new_credential_fingerprint="f"*64)
        provider=dict(version=1,classification="OFFICIAL_PROVIDER_DENIED_REQUALIFICATION_CONFIRMED",checked_at=stamp,
            request_index_sha256=m["request_index_sha256"],uncertain_third_attempt_sha256=m["uncertain_third_attempt_sha256"],
            provider_correlation_sha256=m["provider_correlation_sha256"],request_identity_verified=True,candidate_receipt_sha256="4"*64,
            current_company_fingerprint=candidate["new_company_fingerprint"],provider_source_verified=True,
            provider_confirmed_denied_auth_no_token_or_pending=True,provider_verified_current_key_license_active=True,provider_verified_current_key_not_blocked=True,
            evidence_sha256="5"*64)
        owner=dict(version=1,action="owner_review_existing_held_account_correction_only",checked_at=stamp,
            qualification_sha256="3"*64,candidate_receipt_sha256="4"*64,provider_receipt_sha256="5"*64,
            owner_same_existing_account=True,owner_preserve_three_attempts_and_cooldowns=True,owner_rollback_only_review=True,
            no_provider_calls=True,evidence_sha256="6"*64)
        return proof,candidate,provider,owner
    def run_sql(self,sql):
        cmd=["psql","-XAtq","-v","ON_ERROR_STOP=1","-h",SOCKET,"-p",str(PORT),"-U","postgres","-d",DB]
        return sp.run(cmd,input=sql.encode(),stdout=sp.PIPE,stderr=sp.PIPE,timeout=20)
    def test_exact_local_proof_and_rollback_only(self):
        m,row=self.load()
        self.assertTrue(row["lease_expired"] and row["reservation_matches_uncertain"] and row["held"] and row["reserved"])
        self.assertEqual(row["snapshot"],m["ledger_snapshot_sha256"])
        proof,candidate,provider,owner=self.receipts()
        mm,rr=held.review_inputs(proof,candidate,provider,owner,"3"*64,"4"*64,"5"*64)
        sql=held.render(mm,rr,candidate,str(uuid4()))
        self.assertTrue(sql.endswith("ROLLBACK;\n"))
        p=self.run_sql(sql)
        self.assertEqual(p.returncode,0,p.stderr.decode())
        self.assertIn(b"HELD401_EXISTING_ACCOUNT_CORRECTION_THREE_UNCERTAIN_IMMUTABLE_ROLLBACK",p.stdout)
        self.assertEqual(fixture.hashes(),(self.rows,m["ledger_snapshot_sha256"]))
        self.assertEqual(held.read_ledger(native.stack,m),row)
        print("HELD401_EXACT_THREE_RESERVED_LEASE_EXPIRED_ROLLBACK_IMMUTABLE_OK")
    def test_provider_evidence_missing_or_stale_blocks_review(self):
        self.load();proof,candidate,provider,owner=self.receipts()
        for k in ("provider_confirmed_denied_auth_no_token_or_pending","provider_verified_current_key_license_active","provider_verified_current_key_not_blocked","provider_source_verified","request_identity_verified"):
            with self.assertRaises(ValueError):held.review_inputs(proof,candidate,dict(provider,**{k:False}),owner,"3"*64,"4"*64,"5"*64)
        with self.assertRaises(ValueError):held.review_inputs(proof,candidate,dict(provider,checked_at=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat()),owner,"3"*64,"4"*64,"5"*64)
        with self.assertRaises(ValueError):held.review_inputs(proof,candidate,provider,dict(owner,owner_rollback_only_review=False),"3"*64,"4"*64,"5"*64)
        with self.assertRaises(ValueError):held.review_inputs(proof,dict(candidate,new_accounts=1),provider,owner,"3"*64,"4"*64,"5"*64)
        print("HELD401_PROVIDER_PENDING_LICENSE_BLOCK_OWNER_PROOF_REQUIRED_OK")
    def test_live_lease_wrong_reservation_and_changed_bucket_fail(self):
        m,row=self.load()
        proof,candidate,provider,owner=self.receipts();sql=held.render(m,row,candidate,str(uuid4()))
        query("UPDATE "+Q+"account SET lease_until=clock_timestamp()+interval '1 minute'")
        mm=dict(m,ledger_snapshot_sha256=fixture.hashes()[1])
        with self.assertRaises(ValueError):held.read_ledger(native.stack,mm)
        query("UPDATE "+Q+"account SET lease_until=clock_timestamp()-interval '1 minute', owner=%s",(str(uuid4()),))
        mm=dict(m,ledger_snapshot_sha256=fixture.hashes()[1])
        with self.assertRaises(ValueError):held.read_ledger(native.stack,mm)
        actual=fixture.hashes();p=self.run_sql(sql)
        self.assertNotEqual(p.returncode,0);self.assertEqual(fixture.hashes(),actual)
        print("HELD401_UNEXPIRED_OR_DIFFERENT_RESERVATION_REVIEW_FAIL_CLOSED_OK")
