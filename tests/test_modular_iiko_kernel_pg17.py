"""Actual disposable PG17 integration; fake provider only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
import os
import threading
import time
import unittest
from uuid import uuid4

import psycopg2
from utils.modular_iiko_kernel import Kernel, Scope, Observation, KnownFailure, MAX_ACCOUNT_BYTES

SCHEMA="wokker_iiko_kernel_lab."
BASE=dict(host="127.0.0.1",port=5432,dbname="wokker_iiko_kernel_fixture",connect_timeout=3)
def connect(user, password):
    return psycopg2.connect(**BASE,user=user,password=password)
def admin():
    return connect("fixture_admin","synthetic_admin_only")
def writer():
    return connect("wokker_iiko_kernel_writer","synthetic_writer_only")
def sales():
    return connect("wokker_iiko_kernel_sales","synthetic_reader_only")
def query(open_conn, sql, args=()):
    conn=open_conn()
    try:
        with conn,conn.cursor() as cur:
            cur.execute(sql,args)
            return cur.fetchall() if cur.description else None
    finally:
        conn.close()

def fixture_row(amount="123.40"):
    return dict(hour=12,payment="Synthetic counter",amount=amount,hour_checks=2,hour_discount="1.00",payment_checks=2)

@unittest.skipUnless(os.getenv("WOKKER_IIKO_KERNEL_PG17_FIXTURE")=="1","isolated PG17 only")
class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        query(admin,Path("tests/fixtures/modular_iiko_kernel_pg17.sql").read_text())

    def setUp(self):
        # fixture administrator cleans only disposable records
        query(admin,"TRUNCATE "+",".join(SCHEMA+x for x in ("publication","snapshot","plan","account")))
        self.scope=Scope(uuid4(),uuid4(),"fixture_a","a"*64)
        self.scope2=Scope(self.scope.account,self.scope.revision,"fixture_b","b"*64)
        query(admin,"INSERT INTO "+SCHEMA+"account(account,revision,active) VALUES (%s,%s,true)",
              (str(self.scope.account),str(self.scope.revision)))
        for s in (self.scope,self.scope2):
            query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES (%s,%s,%s,%s,true)",
                  (str(s.account),str(s.revision),s.restaurant,s.mapping))
        self.kernel=Kernel(writer,enabled=True,fixture_only=True)
        self.calls=0
        self.lock=threading.Lock()

    def observation(self,scope,days):
        with self.lock:
            self.calls+=1
        return Observation(scope,datetime.now(timezone.utc),True,{d:[fixture_row()] for d in days})

    def expire(self):
        query(admin,"UPDATE "+SCHEMA+"account SET not_before='-infinity'")
        query(admin,"UPDATE "+SCHEMA+"plan SET next_due='-infinity'")

    def current(self):
        return query(sales,"SELECT restaurant,business_day,generation,payload,freshness FROM "+SCHEMA+"sales_current ORDER BY restaurant,business_day")

    def test_default_off_and_unqualified_no_connection(self):
        def forbidden():
            raise AssertionError("no DB")
        self.assertEqual(Kernel(forbidden).run(self.scope,self.observation),"disabled")
        self.assertEqual(Kernel(forbidden,enabled=True).run(self.scope,self.observation),"disabled")
        bad=Scope(self.scope.account,self.scope.revision,self.scope.restaurant,"bad")
        self.assertEqual(Kernel(forbidden,enabled=True,fixture_only=True).run(bad,self.observation),"unqualified")
        self.assertEqual(self.calls,0)
        self.assertRaises(ValueError,Kernel(admin,enabled=True,fixture_only=True).run,self.scope,self.observation)
        self.assertEqual(self.calls,0)

    def test_one_provider_batch_serves_concurrent_consumers_and_incremental_versions(self):
        entered=threading.Event()
        release=threading.Event()
        def slow(s,d):
            entered.set()
            assert release.wait(5)
            return self.observation(s,d)
        started=time.monotonic()
        with ThreadPoolExecutor(max_workers=12) as ex:
            winner=ex.submit(self.kernel.run,self.scope,slow)
            self.assertTrue(entered.wait(5))
            others=[ex.submit(self.kernel.run,self.scope2 if i%2 else self.scope,self.observation) for i in range(10)]
            self.assertEqual([x.result(5) for x in others],["busy"]*10)
            release.set()
            self.assertEqual(winner.result(5),"published")
        self.assertEqual(self.calls,1)
        self.assertEqual(len(self.current()),2)
        assert all(r[2]==1 and r[4]=="fresh" for r in self.current())
        for _ in range(10):
            self.assertEqual(len(self.current()),2)
        self.assertEqual(self.kernel.run(self.scope,self.observation),"cooldown")
        self.assertEqual(self.calls,1)
        self.expire()
        self.assertEqual(self.kernel.run(self.scope,self.observation),"published")
        self.assertEqual(self.calls,2)
        self.assertEqual([r[2] for r in self.current()],[1,1])
        budget=query(admin,"SELECT logical_bytes,version_count FROM "+SCHEMA+"account")
        self.assertEqual(budget[0][1],2)
        self.expire()
        def changed(sc,days):
            ob=self.observation(sc,days)
            ob.rows[days[1]][0]["amount"]="124.40"
            return ob
        self.assertEqual(self.kernel.run(self.scope,changed),"published")
        self.assertEqual(self.calls,3)
        self.assertEqual([r[2] for r in self.current()],[1,2])
        self.assertEqual(len(query(sales,"SELECT * FROM "+SCHEMA+"sales_versions")),3)
        print("MOCK_PROVIDER_BATCHES=3 UNCHANGED_GENERATION_WRITES=0 CHANGED_GENERATION_WRITES=1 CONCURRENT_CONTENDERS=10 CONSUMER_READS=10 elapsed_s=%.3f"%(time.monotonic()-started),flush=True)

    def test_unknown_partial_preserves_last_good_and_survives_restart(self):
        self.assertEqual(self.kernel.run(self.scope,self.observation),"published")
        old=self.current()
        self.expire()
        def partial(s,days):
            return Observation(s,datetime.now(timezone.utc),True,{days[0]:[fixture_row("999")],days[1]:[]})
        self.assertEqual(self.kernel.run(self.scope,partial),"hold")
        new=self.current()
        self.assertEqual([r[:4] for r in old],[r[:4] for r in new])
        self.assertEqual([r[4] for r in new],["stale","stale"])
        self.assertEqual(Kernel(writer,enabled=True,fixture_only=True).run(self.scope2,self.observation),"hold")
        self.assertEqual(self.calls,1)

    def test_known_rate_limit_shared_cooldown(self):
        self.assertEqual(self.kernel.run(self.scope,self.observation),"published")
        self.expire()
        def limited(*_):
            raise KnownFailure(limited=True)
        self.assertEqual(self.kernel.run(self.scope,limited),"limited")
        self.assertEqual(self.kernel.run(self.scope2,self.observation),"cooldown")
        self.assertEqual([r[4] for r in self.current()],["stale","stale"])
        self.expire()
        self.assertEqual(self.kernel.run(self.scope,self.observation),"published")

    def test_abandoned_claim_is_not_replayed(self):
        self.assertEqual(self.kernel._claim(self.scope)[0],"claimed")
        query(admin,"UPDATE "+SCHEMA+"account SET claimed_at=clock_timestamp()-interval '100 seconds'")
        self.assertEqual(self.kernel.run(self.scope2,self.observation),"hold")
        self.assertEqual(self.calls,0)
        self.assertEqual(query(admin,"SELECT held FROM "+SCHEMA+"account"),[(True,)])

    def test_mapped_scope_and_role_boundaries(self):
        bad=Scope(self.scope.account,self.scope.revision,self.scope.restaurant,"f"*64)
        self.assertEqual(self.kernel.run(bad,self.observation),"unqualified")
        for open_conn, sql in (
            (sales,"SELECT * FROM "+SCHEMA+"snapshot"),
            (sales,"SELECT * FROM "+SCHEMA+"plan"),
            (sales,"UPDATE "+SCHEMA+"plan SET state='published'"),
            (writer,"UPDATE "+SCHEMA+"plan SET mapping='x'"),
            (writer,"DELETE FROM "+SCHEMA+"snapshot"),
            (writer,"UPDATE "+SCHEMA+"account SET active=false"),
        ):
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                query(open_conn,sql)
        self.assertEqual(self.calls,0)
        self.assertEqual(self.kernel.run(self.scope,self.observation),"published")
        query(admin,"UPDATE "+SCHEMA+"plan SET active=false WHERE restaurant='fixture_a'")
        self.assertEqual(self.current(),[])

    def test_exact_projection_and_duplicate_active_scope(self):
        self.assertEqual(self.kernel.run(self.scope,self.observation),"published")
        rows=query(sales,"SELECT account::text,revision::text,mapping FROM "+SCHEMA+"sales_current")
        self.assertEqual(rows,[(str(self.scope.account),str(self.scope.revision),self.scope.mapping)]*2)
        other=Scope(uuid4(),uuid4(),self.scope.restaurant,"c"*64)
        query(admin,"INSERT INTO "+SCHEMA+"account(account,revision,active) VALUES (%s,%s,true)",
              (str(other.account),str(other.revision)))
        with self.assertRaises(psycopg2.errors.UniqueViolation):
            query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES (%s,%s,%s,%s,true)",
                  (str(other.account),str(other.revision),other.restaurant,other.mapping))
        # Existing immutable snapshot cannot be relabelled through editing its plan.
        with self.assertRaises(psycopg2.errors.ForeignKeyViolation):
            query(admin,"UPDATE "+SCHEMA+"plan SET mapping=%s WHERE restaurant=%s",("d"*64,self.scope.restaurant))

    def test_storage_budget_keeps_last_good_without_delete(self):
        self.assertEqual(self.kernel.run(self.scope,self.observation),"published")
        before=self.current()
        query(admin,"UPDATE "+SCHEMA+"account SET logical_bytes=%s",(MAX_ACCOUNT_BYTES,))
        self.expire()
        def changed(sc,days):
            ob=self.observation(sc,days)
            ob.rows[days[1]][0]["amount"]="999"
            return ob
        self.assertEqual(self.kernel.run(self.scope,changed),"hold")
        self.assertEqual([r[:4] for r in self.current()],[r[:4] for r in before])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"snapshot"),[(2,)])
        self.assertEqual([r[4] for r in self.current()],["stale","stale"])

    def test_mapping_revocation_mid_call_never_publishes(self):
        def revoke(s,d):
            query(admin,"UPDATE "+SCHEMA+"plan SET active=false WHERE restaurant='fixture_a'")
            return self.observation(s,d)
        self.assertEqual(self.kernel.run(self.scope,revoke),"hold")
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"snapshot"),[(0,)])

    def test_incomplete_metric_row_and_extra_field_hold(self):
        for mutate in ("extra","mismatch","unknown"):
            self.expire()
            query(admin,"UPDATE "+SCHEMA+"account SET held=false,owner=NULL,claimed_at=NULL")
            def invalid(s,d):
                row=fixture_row()
                if mutate=="extra":row["customer"]="synthetic"
                if mutate=="mismatch":row["payment_checks"]=999
                if mutate=="unknown":row["hour_checks"]=None
                return Observation(s,datetime.now(timezone.utc),True,{i:[row] for i in d})
            self.assertEqual(self.kernel.run(self.scope,invalid),"hold")
            self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"snapshot"),[(0,)])


if __name__=="__main__":
    unittest.main()
