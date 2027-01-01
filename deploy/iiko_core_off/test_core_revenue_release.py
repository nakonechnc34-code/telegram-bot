"""Closed synthetic release/re-hold + real 4-call PG17.12 and TLS rehearsal."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
from dataclasses import replace
from types import SimpleNamespace
import json
import os
import tempfile
import core_revenue_host as host
import core_scope_evidence_check as scopecheck
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_revenue_warmup_fixture as prior
import test_qualification as q
import revenue_warmup_fixture as f
import core_revenue_release as r
import core_revenue_worker as w

class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):q.Qualification.setUpClass()
    def setUp(self):
        prior.Warmup.setUp(self)
        q.query("UPDATE "+q.Q+"account SET held=true")
        self.commit=dict(account=self.account,new_revision=self.revision,credential_fingerprint=self.fp,
            database_oid=q.query("SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0])
        base=self.sql(r.inspect_sql(self.commit));self.commit["after_snapshot_sha256"]=base["snapshot"];self.before=base
    def _make_arm(self,write,department):return prior.Warmup._make_arm(self,write,department)
    def sql(self,sql):
        # Split final result SELECT from exact transaction prefix and final
        # COMMIT/ROLLBACK to observe result through psycopg2. Prefix includes
        # original DO guard unchanged; no alternate SQL semantics.
        prefix,select=sql.rsplit("SELECT jsonb_build_object",1)
        body,end=select.rsplit(";\n",2)[:2]
        conn=q.psycopg2.connect(host=q.SOCKET,port=q.PORT,dbname=q.DB,user="postgres")
        try:
            conn.autocommit=True
            with conn.cursor() as cur:
                cur.execute(prefix)
                cur.execute("SELECT jsonb_build_object"+body)
                result,=cur.fetchone()
                cur.execute(end)
                return result
        finally:conn.close()

    def test_exact_release_rollback_commit_four_reads_rehold(self):
        self.assertTrue(self.before["same"] and self.before["held"])
        expected=self.sql(r.release_sql(self.commit,review=True))
        self.assertEqual(self.sql(r.inspect_sql(self.commit)),self.before)
        self.assertFalse(expected["held"])
        self.assertEqual(expected["attempts"],self.before["attempts"])
        applied=self.sql(r.release_sql(self.commit,review=False))
        self.assertEqual(applied,expected)
        arm=self.make_arm()
        self.assertEqual(arm.applied_snapshot,applied["snapshot"])
        with q.local_provider(self.cert,self.key) as p:
            sha=f.run_fixture(arm,dict(q.VALUES))
            self.assertEqual(p.calls,list(r.FOUR))
        end=self.sql(r.inspect_sql(self.commit))
        self.assertEqual(len(r.check_rows(end["attempts"],self.before["attempts"])),4)
        after=self.sql(r.rehold_sql(self.commit))
        self.assertTrue(after["held"]);self.assertFalse(after["reserved"])
        self.assertEqual(end["attempts"],after["attempts"])
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(4,)])
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))

    def test_cooldown_not_shortened_even_when_fresh_snapshot(self):
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '600 seconds' WHERE bucket='olap'")
        self.commit["after_snapshot_sha256"]=self.sql(r.inspect_sql(self.commit))["snapshot"]
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
        self.assertTrue(self.sql(r.inspect_sql(self.commit))["held"])

    def test_changed_prior_or_identity_denied(self):
        q.query("UPDATE "+q.Q+"attempt SET state='complete' WHERE state='uncertain'")
        with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
        self.assertTrue(self.sql(r.inspect_sql(self.commit))["held"])

    def test_batch_contender_denies_release(self):
        conn=q.psycopg2.connect(host=q.SOCKET,port=q.PORT,dbname=q.DB,user="postgres")
        try:
            with conn,conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_lock(6144,977)")
                with self.assertRaises(Exception):self.sql(r.release_sql(self.commit,review=False))
        finally:conn.close()
        self.assertTrue(self.sql(r.inspect_sql(self.commit))["held"])

    def test_rehold_preserves_uncertain_reservation(self):
        self.sql(r.release_sql(self.commit,review=False))
        owner,request=str(uuid4()),str(uuid4())
        q.query("UPDATE "+q.Q+"account SET owner=%s,request=%s,lease_until=clock_timestamp()+interval '60 seconds'",(owner,request))
        q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'uncertain')",(self.account,request,owner,r.AUTH))
        pending=self.sql(r.inspect_sql(self.commit));after=self.sql(r.rehold_sql(self.commit))
        self.assertTrue(after["held"] and after["reserved"])
        self.assertEqual(after["attempts"],pending["attempts"])
        self.assertEqual(q.query("SELECT owner::text,request::text FROM "+q.Q+"account"),[(owner,request)])

    def test_exact_cyrillic_profile_and_real_nonpublishable_stage(self):
        card={"key":"Беляево_Ё","name":"Fixture Point","code":"A1"}
        card["digest"]=r.sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode())
        self.assertEqual(r.mapping_digest(card),card["digest"])
        self.assertNotEqual(card["digest"],r.sha(json.dumps(["Беляево_Е",card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode()))
        with self.assertRaises(Exception):r.mapping_digest(dict(card,key="Беляево_Е"))
        for key in ("Беляево\u0301"," Беляево","Беляево\u200b"):
            with self.assertRaises(Exception):r.mapping_digest(dict(card,key=key))
        arm=self.make_arm()
        proxy=SimpleNamespace(current=arm.current,scope=arm.scope,days=arm.days,department=arm.department,organization=str(uuid4()),
            pin=arm.pin,index_pin="1"*64,receipt_sha="2"*64,scope_pin="3"*64,
            release_snapshot="4"*64,state_dir=arm.state_dir)
        from decimal import Decimal
        result={day:[dict(sale_date=day,total_amount=Decimal("123.40"),opening_hour=12,payment_method="Cash")] for day in arm.days}
        sha=w.stage(proxy,result,"5"*64);raw=(self.state/(sha+".json")).read_bytes();doc=r.decode(raw)
        self.assertEqual(r.sha(raw),sha)
        self.assertEqual(doc["format"],r.FORMAT);self.assertFalse(doc["publication_allowed"]);self.assertFalse(doc["metrics_qualified"])
        self.assertTrue(all(x["rows"][0]["hour_checks"] is None for x in doc["days"].values()))

class Contract(unittest.TestCase):
    def test_exact_scope_required_and_native_approval_no_default(self):
        now=datetime.now(timezone.utc)
        commit={"account":str(uuid4()),"new_revision":str(uuid4())}
        card={"key":"Беляево_Ё","name":"Fixture Point","code":"A1"}
        card["digest"]=r.sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode())
        scope=dict(version=1,action="CORE_INDEPENDENT_SINGLE_POINT_FOUR_READ_SCOPE_REVIEW",checked_at=now.isoformat(),
            expires_at=(now+timedelta(minutes=8)).isoformat(),account=commit["account"],revision=commit["new_revision"],
            card=card,department=str(uuid4()),organization=str(uuid4()),directory_evidence_sha256="1"*64,
            department_evidence_sha256="2"*64,provider_policy_sha256="3"*64,old_callers_evidence_sha256="4"*64,
            legacy_deploy_sha="5"*40,quiet_since=(now-timedelta(hours=2)).isoformat(),
            fence_until=(now+timedelta(hours=1)).isoformat(),provider_ca_path="/fixture/ca.pem",provider_ca_sha256="6"*64,
            provider_ipv4="8.8.8.8",exact_paths=list(r.FOUR),
            quota_policy_reviewed=True,remaining_capacity_unknown=True,independent_directory_verified=True,
            independent_department_verified=True,active_not_office=True,company_authorized=True,
            all_known_callers_fenced=True,known_inflight_zero=True,integration_disconnected=True)
        self.assertEqual(r.scope_proof(scope,commit,now),scope)
        for key,value in (("independent_department_verified",False),("independent_directory_verified",False),
                          ("known_inflight_zero",False),("organization",""),("exact_paths",list(r.FOUR)+[r.FOUR[-1]]),
                          ("revision",str(uuid4())),("expires_at",(now+timedelta(seconds=30)).isoformat())):
            with self.assertRaises(Exception):r.scope_proof(dict(scope,**{key:value}),commit,now)
        with patch.object(host.os,"isatty",return_value=False),self.assertRaises(Exception):
            host.approve(r,scope,"1"*64,"2"*64,["2026-12-31","2027-01-01"])

    def test_exact_native_digit(self):
        host.exact_native_answer("1\n")
        for invalid in ("","\n","1","01\n","1 \n"," 1\n","2\n","1\r\n"):
            with self.assertRaises(Exception):host.exact_native_answer(invalid)

    def test_ca_copy_mode_survives_private_umask(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"ca.pem"
            previous=os.umask(0o077)
            try:
                # Actual host uses UID0; synthetic test uses current native UID
                # to verify behavior without elevating on CI.
                host.put(p,b"fixture-ca",os.getuid(),0o444)
                self.assertEqual(p.stat().st_mode&0o777,0o444)
                with self.assertRaises(FileExistsError):host.put(p,b"overwrite",os.getuid(),0o444)
            finally:os.umask(previous)

class PriorScopeEvidence(unittest.TestCase):
    def records(self):
        card={"key":"fixture_a","name":"Fixture Point","code":"A1"}
        raw=r.enc(card);now=datetime.now(timezone.utc).isoformat()
        mapping=r.sha(json.dumps([card["key"],card["name"],card["code"]],separators=(",",":"),ensure_ascii=False).encode())
        account,revision=str(uuid4()),str(uuid4())
        proof=dict(checked_at=now,card_sha256=r.sha(raw),pg_version="17.12",**{k:True for k in scopecheck.FLAGS})
        common=dict(account=account,revision=revision)
        manifest=dict(common,mode="owner_attested_corrected_single_auth_only",card=dict(card,digest=mapping))
        authority=dict(common,mapping=mapping,mapping_frozen=True,active_not_office=True,company_owner=True,app_authorized=True)
        provider=dict(common,exact_paths=[r.AUTH],max_calls=1)
        return dict(zip(scopecheck.NAMES,(raw,r.enc(proof),r.enc(manifest),r.enc(authority),r.enc(provider))))

    def test_auth_only_archive_never_qualifies_provider_mapping(self):
        records=self.records()
        result=scopecheck.inspect_records(records)
        self.assertEqual(result,"CORE_PRIOR_ARCHIVE_LOCAL_CARD_OK_DEPARTMENT_ORGANIZATION_UNPROVEN")
        self.assertNotIn("Fixture Point",result)
        for file,key,value in (("evidence-card.json","name","changed"),
             ("proof-authority.json","department",str(uuid4())),
             ("proof-provider.json","exact_paths",list(r.FOUR)),
             ("proof-manifest.json","revision",str(uuid4()))):
            altered=dict(records)
            altered[file]=r.enc(dict(r.decode(records[file]),**{key:value}))
            with self.assertRaises(Exception):scopecheck.inspect_records(altered)
