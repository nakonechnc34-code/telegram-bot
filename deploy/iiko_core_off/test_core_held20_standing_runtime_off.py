"""Actual PG17.12 Unix GateCore and TLS fixture only."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
from uuid import uuid4
import core_held20_standing_runtime_off as a
import core_automatic_plan_off as p
import core_standing_relay as relay
import core_network_revenue_release as r
import test_core_network_revenue_host as host
import test_qualification as q
from scripts import check_iiko_sales_access as access

class Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):host.Gate.setUpClass()
    def sql(self,s):return host.Gate.sql(self,s)
    def _make_arm(self,*x):return host.Gate._make_arm(self,*x)
    def setUp(self):
        host.Gate.setUp(self)
        for method in r.FOUR*2:
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
                    (self.account,str(uuid4()),str(uuid4()),method))
        self.seed=self.read()
    def raw_sql(self,sql):
        prefix,rest=sql.split("SELECT jsonb_build_object",1);body,end=rest.rsplit(";\n",2)[:2]
        conn=q.psycopg2.connect(host=q.SOCKET,port=q.PORT,dbname=q.DB,user="postgres")
        try:
            conn.autocommit=True
            with conn.cursor() as cur:
                cur.execute(prefix);cur.execute("SELECT jsonb_build_object"+body)
                ret,=cur.fetchone();cur.execute(end);return ret
        finally:conn.close()
    def read(self):return self.raw_sql(p.inspect_sql(self.commit))
    def release(self):
        sql=a.release_review_sql(self.commit,self.seed)
        review=self.raw_sql(sql);self.assertEqual(self.read()["snapshot"],self.seed["snapshot"])
        # The only COMMIT path is this disposable fixture.
        applied=self.raw_sql(sql[:-len("ROLLBACK;\n")]+"COMMIT;\n")
        self.assertEqual(applied,review);released=self.read()
        self.assertFalse(released["held"]);self.assertEqual(released["attempts"],self.seed["attempts"])
        return released
    def arm(self,released,max_batches=2):
        prior=self.make_arm();base=prior.base
        class View:
            def __getattr__(this,k):
                extra={"cards":tuple(self.cards),"department":None,"doc":dict(prior_rows=released["attempts"],
                     released_snapshot_sha256=released["snapshot"],max_batches=max_batches),"pin":"d"*64}
                if k in extra:return extra[k]
                return getattr(base,k)
            def current(this):base.current()
        return View()
    def test_exact_standing_revenue_then_wait_and_rehold(self):
        released=self.release();arm=self.arm(released)
        with a.Journal(self.state) as j,host.local_group(self.cert,self.key,self.cards,"partial") as (calls,bad,connect):
            runner=a.Runner(arm,dict(q.VALUES),connect,j)
            with a.enabled(),runner.store.batch():
                self.assertEqual(runner.step()[0],"PRIVATE_REVENUE_STAGED")
                self.assertEqual(calls,list(r.FOUR));self.assertFalse(bad)
                self.assertEqual(runner.step()[0],"STOP_POLICY_OR_COOLDOWN") # fixture scope expires in 4m, real bucket ≥10m
                self.assertEqual(calls,list(r.FOUR))
                done=runner.store.rehold_clean(runner.expected)
                self.assertTrue(done["held"]);self.assertEqual(len(done["history"]),24)
                self.assertTrue(all(x in done["history"] for x in released["attempts"]))
                self.assertFalse(j.unresolved())
            raw=next(self.state.glob("*.candidate")).read_bytes();doc=r.decode(raw)
            self.assertEqual(sum(len(x) for x in doc["days"].values()),27)
            self.assertFalse(doc["publication_allowed"]);self.assertFalse(doc["metrics_qualified"])
            self.assertTrue(all(v not in raw for v in (b"fixture-token",b"fixture-secret",b"fixture-key")))
            self.assertEqual(q.query("SELECT count(*) FROM "+q.Q+"method WHERE not_before>clock_timestamp()+interval '9 minutes'"),[(4,)])
    def test_401_denied_held_no_retry(self):
        released=self.release();arm=self.arm(released)
        with a.Journal(self.state) as j:
            runner=a.Runner(arm,dict(q.VALUES),lambda *_:None,j)
            with patch.object(access,"_iiko_request_legacy",side_effect=access.ProbeHTTPError("private fixture",status=401)) as call,a.enabled(),runner.store.batch():
                self.assertEqual(runner.step()[0],"STOP_ERROR_NO_RETRY");self.assertEqual(call.call_count,1)
                result=runner.store.read();self.assertTrue(result["held"]);self.assertTrue(result["reserved"])
                self.assertEqual(len(result["history"]),21)
                self.assertFalse(list(self.state.glob("*.candidate")))
    def test_known_503_no_new_generation(self):
        from test_core_held18_two_read_worker_off import local_failure
        released=self.release();arm=self.arm(released)
        with a.Journal(self.state) as j,local_failure(self.cert,self.key) as (calls,bad,connect):
            runner=a.Runner(arm,dict(q.VALUES),connect,j)
            with a.enabled(),runner.store.batch():
                self.assertEqual(runner.step()[0],"STOP_ERROR_NO_RETRY")
                self.assertEqual(calls,list(r.FOUR[:2]));self.assertFalse(bad)
                self.assertFalse(list(self.state.glob("*.candidate")))
                done=runner.store.rehold_clean(runner.expected)
                self.assertTrue(done["held"]);self.assertEqual(len(done["history"]),22)
                self.assertTrue(all(x in done["history"] for x in released["attempts"]))
    def test_429_deferred_no_second_call_or_reset(self):
        released=self.release();arm=self.arm(released)
        with a.Journal(self.state) as j,host.local_group(self.cert,self.key,self.cards,"limited") as (calls,bad,connect):
            runner=a.Runner(arm,dict(q.VALUES),connect,j)
            with a.enabled(),runner.store.batch():
                status,until=runner.step();self.assertEqual(status,"STOP_ERROR_NO_RETRY")
                self.assertIsNone(until)
                self.assertEqual(calls,list(r.FOUR));self.assertFalse(bad)
                self.assertEqual(calls,list(r.FOUR))
                self.assertFalse(list(self.state.glob("*.candidate")))
                done=runner.store.rehold_clean(runner.expected);self.assertTrue(done["held"])
    def test_cooldown_release_and_duplicate_runtime_block(self):
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '10 minutes' WHERE bucket='olap'")
        current=self.read()
        with self.assertRaises(Exception):self.raw_sql(a.release_review_sql(self.commit,current))
        self.assertEqual(self.read()["snapshot"],current["snapshot"])
        q.query("UPDATE "+q.Q+"method SET not_before='-infinity'")
        self.seed=self.read();released=self.release();arm=self.arm(released)
        with a.Journal(self.state) as j:
            runner=a.Runner(arm,dict(q.VALUES),lambda *_:None,j,relay_ready=lambda:False)
            with a.enabled(),runner.store.batch():
                self.assertEqual(runner.step()[0],"WAIT_RELAY_NO_PROVIDER")
                self.assertFalse(j.unresolved());self.assertEqual(self.read()["snapshot"],released["snapshot"])
                runner.store.rehold_clean(runner.expected)
            # A private unresolved intent must not be automatically restarted.
            intent=a.plan_intent(arm,dict(snapshot=released["snapshot"],history=released["attempts"],held=False,reserved=False),0)
            j.begin_runtime(intent)
        with a.Journal(self.state) as j:
            runner=a.Runner(arm,dict(q.VALUES),lambda *_:None,j)
            with self.assertRaises(ValueError):runner.serve()

class Policy(unittest.TestCase):
    def doc(self,t):
        card=host.card(0)
        rows=[dict(digest=p.sha(str(i).encode()),request=str(uuid4()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(20)]
        return dict(version=1,mode=a.MODE,checked_at=t.isoformat(),expires_at=(t+timedelta(hours=1)).isoformat(),owner_reference="fixture",
          scope_sha256="1"*64,network_index_sha256="2"*64,reconciliation_index_sha256="3"*64,
          account=str(uuid4()),revision=str(uuid4()),credential_fingerprint="4"*64,company_fingerprint="5"*64,binding_sha256="6"*64,
          released_snapshot_sha256="7"*64,prior_rows=sorted(rows,key=lambda x:x["request"]),cards=[card],anchor=card,
          ca_path="/qualification/provider-ca.pem",ca_sha256="8"*64,socket_dir="/run/postgresql",port=5432,device=1,inode=1,socket_uid=999,
          database_oid=1,state_dir="/runtime-state",provider_ipv4="8.8.8.8",limits=[2,600,60,1000],max_batches=2,max_calls_per_batch=4,
          exact_paths=list(r.FOUR),network_target_seconds=180,owner_standing_read_only_approved=True,all_known_other_callers_fenced=True,
          unknown_external_callers_accepted=True,roster_frozen=True,no_publication=True,no_metrics=True,no_stoplists=True,no_extra_history=True)
    def test_standing_scope_and_relay_bounds(self):
        t=a.now();d=self.doc(t);self.assertEqual(a.validate_policy(d,t),d)
        for change in (dict(no_metrics=False),dict(max_batches=13),dict(limits=[2,60,60,1000]),dict(expires_at=(t+timedelta(hours=3)).isoformat()),
                       dict(owner_standing_read_only_approved=False),dict(provider_ipv4="127.0.0.1")):
            with self.assertRaises(Exception):a.validate_policy(dict(d,**change),t)
        w=relay.Window(2,1000)
        for i in range(4):self.assertLessEqual(w.allowed(100+i),170)
        with self.assertRaises(ValueError):w.allowed(105)
        for i in range(4):w.allowed(800+i)
        with self.assertRaises(ValueError):w.allowed(900)
