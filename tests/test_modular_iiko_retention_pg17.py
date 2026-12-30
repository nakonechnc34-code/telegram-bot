"""Actual disposable PG17 retention protocol tests, synthetic facts only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
from pathlib import Path
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from uuid import uuid4

import psycopg2
from utils.modular_iiko_kernel import Scope,_normalize,Kernel,Observation
from test_modular_iiko_kernel_pg17 import admin, writer, sales, query, SCHEMA, connect, fixture_row

def consumer_b():
    return connect("wokker_iiko_consumer_b","synthetic_consumer_b_only")
def gc():
    return connect("wokker_iiko_retention_gc","synthetic_gc_only")

@unittest.skipUnless(os.getenv("WOKKER_IIKO_KERNEL_PG17_FIXTURE")=="1","isolated PG17 only")
class Retention(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        query(admin,Path("tests/fixtures/modular_iiko_kernel_pg17.sql").read_text())
        query(admin,Path("tests/fixtures/modular_iiko_retention_pg17.sql").read_text())

    def setUp(self):
        query(admin,"TRUNCATE "+",".join(SCHEMA+x for x in ("checkpoint","consumer_facts","consumer",
              "retired_payload","lineage","publication","snapshot","plan","account")))
        query(admin,"UPDATE "+SCHEMA+"retention_budget SET logical_bytes=0,versions=0,lineage_count=0,facts_bytes=0,facts_count=0")
        self.scope=Scope(uuid4(),uuid4(),"fixture_a","a"*64)
        self.args=(str(self.scope.account),str(self.scope.revision),self.scope.restaurant,self.scope.mapping)
        self.day=datetime.now(timezone.utc).date()-timedelta(days=4)
        self.c1,self.c2=str(uuid4()),str(uuid4())
        query(admin,"INSERT INTO "+SCHEMA+"account(account,revision,active) VALUES (%s,%s,true)",self.args[:2])
        query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES (%s,%s,%s,%s,true)",self.args)
        self.payload={}
        self.bytes={}
        for gen,hours in enumerate((72,71,12,1,0),1):
            self.seed(gen,hours)
        query(admin,"INSERT INTO "+SCHEMA+"publication(account,revision,restaurant,business_day,generation,observed_at) VALUES (%s,%s,%s,%s,5,clock_timestamp())",
              (*self.args[:3],self.day))
        query(admin,"UPDATE "+SCHEMA+"account SET logical_bytes=%s,version_count=5",(sum(self.bytes.values()),))

    def seed(self,gen,hours):
        payload,digest=_normalize([fixture_row(str(100+gen)+".00")])
        observed=datetime.now(timezone.utc)-timedelta(hours=hours)
        b=len(payload.encode())
        query(admin,"INSERT INTO "+SCHEMA+"snapshot(account,revision,restaurant,mapping,business_day,generation,observed_at,payload,digest,canonical_bytes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)",
              (*self.args,self.day,gen,observed,payload,digest,b))
        self.payload[gen]=(digest,payload)
        self.bytes[gen]=b

    def register(self,cid,role,state="active"):
        query(admin,"INSERT INTO "+SCHEMA+"consumer(consumer,account,revision,restaurant,mapping,role_name,state) VALUES (%s,%s,%s,%s,%s,%s,%s)",
              (cid,*self.args,role,state))

    def both(self):
        self.register(self.c1,"wokker_iiko_kernel_sales")
        self.register(self.c2,"wokker_iiko_consumer_b")

    def read(self,op,cid,args=None):
        return query(op,"SELECT * FROM "+SCHEMA+"read_next(%s,%s,%s,%s,%s,%s)",(cid,*(args or self.args),self.day))

    def ack_sql(self,cid,gen,digest=None,payload=None,args=None):
        dig,body=self.payload[gen]
        return ("SELECT "+SCHEMA+"persist_fact_and_ack(%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)",
                (cid,*(args or self.args),self.day,gen,digest or dig,payload or body))

    def ack(self,op,cid,gen,**kwargs):
        return query(op,*self.ack_sql(cid,gen,**kwargs))[0][0]

    def acknowledge(self,op,cid,end):
        for gen in range(1,end+1):
            self.assertEqual(self.read(op,cid)[0][0],gen)
            self.assertEqual(self.ack(op,cid,gen),"acked")

    def prune(self,batch=50,args=None):
        return query(gc,"SELECT * FROM "+SCHEMA+"prune_scope(%s,%s,%s,%s,%s,%s)",
                     (*(args or self.args),self.day,batch))[0]

    def retained(self):
        return query(admin,"SELECT generation FROM "+SCHEMA+"snapshot ORDER BY generation")

    def test_quorum_pending_lagging_horizon_and_immutable_lineage(self):
        self.assertEqual(self.prune(),("consumer_hold",0,0))
        self.register(self.c1,"wokker_iiko_kernel_sales")
        self.register(self.c2,"wokker_iiko_consumer_b","pending")
        self.acknowledge(sales,self.c1,5)
        self.assertEqual(self.prune(),("consumer_hold",0,0))
        with self.assertRaises(psycopg2.Error):
            self.read(consumer_b,self.c2)
        query(admin,"UPDATE "+SCHEMA+"consumer SET state='active' WHERE consumer=%s",(self.c2,))
        self.assertEqual(self.prune(),("consumer_hold",0,0))
        self.acknowledge(consumer_b,self.c2,5)
        self.assertEqual(self.prune(1),("pruned",1,self.bytes[1]))
        self.assertEqual(self.prune(),("pruned",1,self.bytes[2]))
        self.assertEqual(self.prune(),("retained",0,0))
        self.assertEqual(self.retained(),[(3,),(4,),(5,)])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"lineage"),[(5,)])
        self.assertEqual(query(admin,"SELECT generation FROM "+SCHEMA+"retired_payload ORDER BY generation"),[(1,),(2,)])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"consumer_facts"),[(10,)])
        self.assertEqual(query(admin,"SELECT logical_bytes,version_count FROM "+SCHEMA+"account"),[(sum(self.bytes[i] for i in (3,4,5)),3)])
        budget=query(admin,"SELECT logical_bytes,versions,lineage_count,facts_bytes,facts_count FROM "+SCHEMA+"retention_budget")[0]
        self.assertEqual(budget,(sum(self.bytes[i] for i in (3,4,5)),3,5,2*sum(self.bytes.values()),10))
        self.assertEqual(self.read(sales,self.c1),[])
        # Repeated ack survives payload retirement because durable facts remain.
        self.assertEqual(self.ack(sales,self.c1,1),"already_ack")

    def test_exact_scope_no_cross_role_no_direct_delete_or_ack_gap(self):
        self.both()
        for op,cid,args in ((sales,self.c2,self.args),(consumer_b,self.c1,self.args),
                            (sales,self.c1,(*self.args[:3],"b"*64)),
                            (sales,self.c1,(self.args[0],str(uuid4()),*self.args[2:]))):
            with self.assertRaises(psycopg2.Error):
                self.read(op,cid,args)
        with self.assertRaises(psycopg2.Error):
            self.ack(sales,self.c1,3)
        with self.assertRaises(psycopg2.Error):
            self.ack(sales,self.c1,1,digest="b"*64)
        with self.assertRaises(psycopg2.Error):
            self.ack(sales,self.c1,1,payload="[]")
        for op,sql in ((sales,"SELECT * FROM "+SCHEMA+"snapshot"),
                       (sales,"SELECT * FROM "+SCHEMA+"consumer_facts"),
                       (sales,"SELECT * FROM "+SCHEMA+"sales_current"),
                       (gc,"DELETE FROM "+SCHEMA+"snapshot"),
                       (gc,"DELETE FROM "+SCHEMA+"consumer_facts"),
                       (writer,"DELETE FROM "+SCHEMA+"lineage"),
                       (writer,"UPDATE "+SCHEMA+"retention_budget SET logical_bytes=0"),
                       (sales,"SET ROLE wokker_iiko_consumer_b")):
            with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                query(op,sql)
        with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            query(sales,"SELECT * FROM "+SCHEMA+"prune_scope(%s,%s,%s,%s,%s,1)",(*self.args,self.day))
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"checkpoint"),[(0,)])
        self.assertEqual(self.ack(sales,self.c1,1),"acked")
        self.assertEqual(self.ack(sales,self.c1,1),"already_ack")

    def test_process_exit_after_uncommitted_fact_rolls_back_ack(self):
        self.both()
        sql,args=self.ack_sql(self.c1,1)
        code="""import sys,json,os
from test_modular_iiko_kernel_pg17 import sales
conn=sales()
with conn.cursor() as c:
 c.execute(sys.argv[1],json.loads(sys.argv[2]))
 assert c.fetchone()==('acked',)
os._exit(0)
"""
        result=subprocess.run([sys.executable,"-c",code,sql,json.dumps([str(a) if isinstance(a,type(self.day)) else a for a in args])],
                              env={**os.environ,"PYTHONPATH":"tests:."},capture_output=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"consumer_facts"),[(0,)])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"checkpoint"),[(0,)])
        self.assertEqual(self.read(sales,self.c1)[0][0],1)
        self.assertEqual(self.ack(sales,self.c1,1),"acked")

    def test_concurrent_ack_prune_waits_rollback_and_no_double_delete(self):
        self.both()
        self.acknowledge(consumer_b,self.c2,5)
        conn=sales()
        try:
            with conn.cursor() as cur:
                cur.execute(*self.ack_sql(self.c1,1))
                self.assertEqual(cur.fetchone(),("acked",))
            with ThreadPoolExecutor(max_workers=1) as pool:
                event=threading.Event()
                def attempt():
                    event.set()
                    return self.prune()
                f=pool.submit(attempt)
                self.assertTrue(event.wait(2))
                time.sleep(.15)
                self.assertFalse(f.done())
                conn.rollback()
                self.assertEqual(f.result(5),("consumer_hold",0,0))
        finally:
            conn.close()
        self.acknowledge(sales,self.c1,5)
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=[f.result(5) for f in [pool.submit(self.prune),pool.submit(self.prune)]]
        self.assertEqual(sum(r[1] for r in result),2)
        self.assertEqual(sum(r[2] for r in result),self.bytes[1]+self.bytes[2])
        self.assertEqual(self.retained(),[(3,),(4,),(5,)])

    def test_revocation_and_provider_hold_do_not_release_gc(self):
        self.both()
        self.acknowledge(sales,self.c1,5)
        self.acknowledge(consumer_b,self.c2,5)
        query(admin,"UPDATE "+SCHEMA+"consumer SET state='revoked' WHERE consumer=%s",(self.c2,))
        self.assertEqual(self.prune(),("consumer_hold",0,0))
        with self.assertRaises(psycopg2.Error):
            self.read(consumer_b,self.c2)
        with self.assertRaises(psycopg2.Error):
            query(admin,"DELETE FROM "+SCHEMA+"consumer WHERE consumer=%s",(self.c2,))
        query(admin,"UPDATE "+SCHEMA+"consumer SET state='active' WHERE consumer=%s",(self.c2,))
        query(admin,"UPDATE "+SCHEMA+"account SET held=true")
        self.assertEqual(self.prune(),("scope_hold",0,0))
        query(admin,"UPDATE "+SCHEMA+"account SET held=false")
        query(admin,"UPDATE "+SCHEMA+"plan SET active=false")
        self.assertEqual(self.prune(),("scope_hold",0,0))
        with self.assertRaises(psycopg2.Error):
            self.read(sales,self.c1)
        self.assertEqual(len(self.retained()),5)

    def test_scope_revocation_serializes_with_authorized_read(self):
        self.both()
        conn=sales()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT generation FROM "+SCHEMA+"read_next(%s,%s,%s,%s,%s,%s)",
                            (self.c1,*self.args,self.day))
                self.assertEqual(cur.fetchall(),[(1,)])
            with ThreadPoolExecutor(max_workers=1) as pool:
                event=threading.Event()
                def revoke():
                    event.set()
                    query(admin,"UPDATE "+SCHEMA+"plan SET active=false")
                f=pool.submit(revoke)
                self.assertTrue(event.wait(2))
                time.sleep(.15)
                self.assertFalse(f.done())
                conn.commit()
                f.result(5)
        finally:
            conn.close()
        with self.assertRaises(psycopg2.Error):
            self.read(sales,self.c1)
        with self.assertRaises(psycopg2.Error):
            self.ack(sales,self.c1,1)
        self.assertEqual(self.prune(),("scope_hold",0,0))

    def test_new_consumer_after_retirement_requires_baseline(self):
        self.register(self.c1,"wokker_iiko_kernel_sales")
        self.acknowledge(sales,self.c1,5)
        self.assertEqual(self.prune()[1],2)
        with self.assertRaises(psycopg2.Error):
            self.register(self.c2,"wokker_iiko_consumer_b")
        self.register(self.c2,"wokker_iiko_consumer_b","pending")
        with self.assertRaises(psycopg2.Error):
            query(admin,"UPDATE "+SCHEMA+"consumer SET state='active' WHERE consumer=%s",(self.c2,))
        self.assertEqual(self.prune(),("consumer_hold",0,0))

    def test_aggregate_and_lineage_budget_abort_without_mutating_current(self):
        for expr in ("logical_bytes=536870912","lineage_count=131072"):
            query(admin,"UPDATE "+SCHEMA+"retention_budget SET "+expr)
            with self.assertRaises(psycopg2.Error):
                self.seed(6,0)
            self.assertEqual(self.retained(),[(1,),(2,),(3,),(4,),(5,)])
            self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"lineage"),[(5,)])
            self.assertEqual(query(admin,"SELECT generation FROM "+SCHEMA+"publication"),[(5,)])
            query(admin,"UPDATE "+SCHEMA+"retention_budget SET logical_bytes=%s,lineage_count=5",(sum(self.bytes.values()),))
        self.register(self.c1,"wokker_iiko_kernel_sales")
        query(admin,"UPDATE "+SCHEMA+"retention_budget SET facts_count=262144")
        with self.assertRaises(psycopg2.Error):
            self.ack(sales,self.c1,1)
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"consumer_facts"),[(0,)])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"checkpoint"),[(0,)])

    def test_kernel_budget_failure_holds_exact_owner_and_no_partial_publication(self):
        query(admin,"UPDATE "+SCHEMA+"retention_budget SET logical_bytes=536870912")
        kernel=Kernel(writer,enabled=True,fixture_only=True)
        calls=[]
        def adapter(scope,days):
            calls.append(1)
            return Observation(scope,datetime.now(timezone.utc),True,{d:[fixture_row()] for d in days})
        self.assertEqual(kernel.run(self.scope,adapter),"hold")
        self.assertEqual(calls,[1])
        self.assertEqual(query(admin,"SELECT held,owner IS NOT NULL FROM "+SCHEMA+"account"),[(True,True)])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"snapshot"),[(5,)])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"lineage"),[(5,)])
        self.assertEqual(query(admin,"SELECT count(*) FROM "+SCHEMA+"publication"),[(1,)])
        self.assertEqual(kernel.run(self.scope,adapter),"hold")
        self.assertEqual(calls,[1])

    def test_synthetic_physical_size_and_wal_probe(self):
        before=query(admin,"SELECT pg_current_wal_insert_lsn()::text")[0][0]
        self.both()
        self.acknowledge(sales,self.c1,5)
        self.acknowledge(consumer_b,self.c2,5)
        self.prune()
        after=query(admin,"SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(),%s::pg_lsn)::bigint",(before,))[0][0]
        size=query(admin,"SELECT pg_total_relation_size(%s::regclass),pg_total_relation_size(%s::regclass),pg_total_relation_size(%s::regclass)",
                   (SCHEMA+"snapshot",SCHEMA+"lineage",SCHEMA+"consumer_facts"))[0]
        self.assertGreater(after,0)
        self.assertTrue(all(x>0 for x in size))
        print("SYNTHETIC_PHYSICAL_SNAPSHOT=%s LINEAGE=%s FACTS=%s WAL_DELTA=%s"%(size[0],size[1],size[2],after),flush=True)

if __name__=="__main__":
    unittest.main()
