"""Actual dedicated Unix gate with six immutable prior attempts and four TLS reads."""
from dataclasses import replace
from pathlib import Path
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_qualification as q
import revenue_warmup_fixture as w
from contract import load


class Warmup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        q.Qualification.setUpClass()

    def setUp(self):
        q.Qualification.setUp(self)
        self.account,self.revision=str(w.FIX_ACCOUNT),str(w.FIX_REVISION)
        q.query("TRUNCATE "+",".join(q.Q+x for x in ("attempt","method","account")))
        q.query("INSERT INTO "+q.Q+"account(account,revision,active,credential_fingerprint,owner_verified,shared_verified,account_seconds,bucket_seconds,lease_seconds,ledger_limit) VALUES(%s,%s,true,%s,true,true,2,600,60,1000)",
                (self.account,self.revision,self.fp))
        for b in ("auth","dictionary","metadata","olap"):
            q.query("INSERT INTO "+q.Q+"method(account,bucket) VALUES(%s,%s)",(self.account,b))
        for i,p in enumerate([w.FOUR[0]]*5+[w.ORG]):
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,%s)",
                    (self.account,str(uuid4()),str(uuid4()),p,"uncertain" if i==2 else "complete"))
        write=q.write
        def provider(path,value):
            if path.name=="provider.json":
                value=dict(value,account_seconds=2,bucket_seconds=600,lease_seconds=60)
            return write(path,value)
        self.make_arm=lambda department=q.DEPT:self._make_arm(provider,department)

    def _make_arm(self,write,department):
        with patch.object(q,"write",side_effect=write):
            base=load(*q.Qualification.arm(self,department=department))
        conn=q.psycopg2.connect(host=q.SOCKET,port=q.PORT,dbname=q.DB,user="postgres")
        try:
            with conn,conn.cursor() as cur:
                rows=tuple(w.attempt_rows(cur));snapshot=w.ledger_snapshot(cur)
        finally:conn.close()
        return w.ReconciledFixture(base,rows,snapshot,"a"*64)

    def assert_no_stage(self):
        self.assertEqual(list(self.state.glob("*.json")),[])

    def test_exact_four_reads_and_immutable_prior(self):
        arm=self.make_arm()
        with q.local_provider(self.cert,self.key) as p:
            sha=w.run_fixture(arm,dict(q.VALUES))
            self.assertEqual(p.calls,list(w.FOUR))
            self.assertFalse(p.bad_request)
        raw=(self.state/(sha+".json")).read_bytes()
        doc=json.loads(raw)
        self.assertEqual(w.digest(raw),sha)
        self.assertEqual(doc["format"],w.FORMAT)
        self.assertFalse(doc["metrics_qualified"])
        self.assertFalse(doc["publication_allowed"])
        self.assertEqual(doc["before_ledger_sha256"],arm.applied_snapshot)
        self.assertTrue(all(v not in raw for v in (b"fixture-token",b"fixture-secret",b"fixture-key")))
        self.assertEqual(len(doc["days"]),2)
        for day in doc["days"].values():
            self.assertEqual(sum(float(r["amount"]) for r in day["rows"]),123.4)
            self.assertTrue(all(r["hour_checks"] is None and r["hour_discount"] is None and r["payment_checks"] is None for r in day["rows"]))
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"attempt"),[(10,)])
        self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(4,)])
        # Second warmup is blocked before any provider I/O.
        with q.local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,[])

    def test_stale_applied_snapshot_zero_calls(self):
        arm=replace(self.make_arm(),applied_snapshot="b"*64)
        with q.local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,[])
        self.assert_no_stage()

    def test_changed_prior_row_zero_calls(self):
        arm=self.make_arm()
        q.query("UPDATE "+q.Q+"attempt SET state='complete' WHERE state='uncertain'")
        with q.local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,[])
        self.assert_no_stage()

    def test_held_account_zero_calls(self):
        arm=self.make_arm()
        q.query("UPDATE "+q.Q+"account SET held=true")
        with q.local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,[])
        self.assert_no_stage()

    def test_prior_cooldown_not_shortened(self):
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '10 minutes' WHERE bucket='olap'")
        arm=self.make_arm()
        with q.local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,[])
        self.assert_no_stage()

    def test_second_collector_zero_calls(self):
        arm=self.make_arm()
        with w.Store(arm).batch():
            with q.local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
                w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,[])
        self.assert_no_stage()

    def test_exact_scope_wrong_mapping_stops_before_olap(self):
        arm=self.make_arm(department=str(uuid4()))
        with q.local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,list(w.FOUR[:3]))
        self.assert_no_stage()

    def test_partial_date_no_stage(self):
        arm=self.make_arm()
        with q.local_provider(self.cert,self.key,"partial") as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,list(w.FOUR))
        self.assert_no_stage()

    def test_rate_limit_no_retry_and_no_stage(self):
        arm=self.make_arm()
        with q.local_provider(self.cert,self.key,"limited") as p, self.assertRaises(Exception):
            w.run_fixture(arm,dict(q.VALUES))
        self.assertEqual(p.calls,list(w.FOUR))
        self.assertEqual(q.query("SELECT not_before>clock_timestamp()+interval '29 minutes' FROM "+q.Q+"account"),[(True,)])
        self.assert_no_stage()
