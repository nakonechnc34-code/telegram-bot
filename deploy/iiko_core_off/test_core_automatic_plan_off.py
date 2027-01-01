"""Exact old grouped parser chain + synthetic PG17 read-only gate planner."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from pathlib import Path
import tempfile,unittest
from uuid import uuid4
import core_automatic_plan_off as a
import core_network_revenue_release as r
import core_network_grouped as group
import core_network_receipt_metrics as m
import test_core_network_grouped as g
import test_core_network_receipt_metrics as mt
import test_core_network_revenue_host as host
import test_qualification as q
from utils import iiko_sales as sales

class Plan(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2027,1,2,9,tzinfo=timezone.utc)
        self.cards=[g.card(i) for i in range(14)]
        self.tree=[dict(children=[g.node(c) for c in self.cards])]
        self.cols=mt.columns()
        self.g=dict(same=True,account=str(uuid4()),revision=str(uuid4()),snapshot="1"*64,
            held=True,reserved=False,observed_at_utc=self.now.isoformat(),account_not_before_utc="-infinity",
            bucket_times=[dict(bucket=b,not_before_utc="-infinity") for b in a.BUCKETS],checked_at_utc=self.now.isoformat(),
            attempts=[dict(request=str(uuid4()),digest=a.sha(str(i).encode()),method=r.FOUR[i%4],
              lane="sales",state="uncertain" if i==1 else "complete",limited_recorded=False) for i in range(16)])
        self.state=a.start_state(self.g,self.now,a.sha(a.enc(self.cards)),None,a.REVENUE,"2"*64)
    def plan(self,state=None,gate=None,now=None):
        now=now or self.now;gate=deepcopy(gate or self.g);gate["checked_at_utc"]=now.isoformat()
        return a.plan(state or self.state,gate,now,(now+timedelta(hours=1)).isoformat())
    def advance_gate(self,gate,p,now,n=4,outcome="complete"):
        after=deepcopy(gate)
        after.update(snapshot=a.sha(a.enc([gate["snapshot"],p["plan_sha256"]])),checked_at_utc=now.isoformat(),
                     observed_at_utc=now.isoformat(),account_not_before_utc=(now+timedelta(seconds=2)).isoformat())
        for i,x in enumerate(p["requests"][:n]):
            status=outcome if i==n-1 else "complete"
            after["attempts"].append(dict(request=x["request"],digest=a.sha(a.enc(x)),method=x["method"],
               lane="sales",state=status,limited_recorded=status=="limited"))
        for x in after["bucket_times"]:x["not_before_utc"]=(now+timedelta(seconds=600)).isoformat()
        return after
    def test_exact_three_phases_22_present_six_unknown_and_no_pub(self):
        p=self.plan();self.assertEqual(p["max_calls"],4);self.assertFalse(p["release_allowed"])
        _,_,meta,_=group.network_scope(self.tree,self.cards,self.cols,g.DAYS)
        data=[g.row(c,d,meta,**{sales.NET_FIELD:100}) for c in self.cards[:11] for d in g.DAYS]
        raw=a.normalize(p,self.tree,self.cards,self.cols,{"data":data})
        self.assertEqual(sum(len(x) for x in r.decode(raw)["days"].values()),22)
        self.assertFalse(r.decode(raw)["fully_matched"])
        after=self.advance_gate(self.g,p,self.now)
        state=a.finish(self.state,p,after,self.now,"SUCCESS",candidate_raw=raw)
        self.assertEqual(state["phase"],m.HOURLY)
        p0=self.plan(state,after,self.now);self.assertEqual(p0["status"],"WAIT_DURABLE_COOLDOWN")
        now=self.now+timedelta(seconds=601);p=self.plan(state,after,now)
        _,entries,meta,fields,_=m.plan(self.tree,self.cards,self.cols,g.DAYS,m.HOURLY)
        data=[dict({sales.DAY_FIELD:str(d),g.NAME:c["name"],g.CODE:c["code"],meta["hour_field"]:12,
                     sales.NET_FIELD:100,mt.CHECKS:3,mt.DISCOUNT:5}) for c in self.cards for d in g.DAYS]
        hourly=a.normalize(p,self.tree,self.cards,self.cols,{"data":data},raw)
        self.assertEqual(sum(len(x) for x in r.decode(hourly)["days"].values()),22)
        self.assertFalse(r.decode(hourly)["fully_matched"])
        after2=self.advance_gate(after,p,now)
        state2=a.finish(state,p,after2,now,"SUCCESS",candidate_raw=hourly)
        self.assertEqual(state2["phase"],m.CHANNEL)
        now2=now+timedelta(seconds=601);p2=self.plan(state2,after2,now2)
        _,entries,meta,fields,_=m.plan(self.tree,self.cards,self.cols,g.DAYS,m.CHANNEL)
        data=[g.row(c,d,meta,**{sales.NET_FIELD:100,mt.CHECKS:3}) for c in self.cards for d in g.DAYS]
        pay=a.normalize(p2,self.tree,self.cards,self.cols,{"data":data},hourly)
        self.assertEqual(sum(len(x) for x in r.decode(pay)["days"].values()),22)
        self.assertFalse(r.decode(pay)["publication_allowed"])
        after3=self.advance_gate(after2,p2,now2)
        done=a.finish(state2,p2,after3,now2,"SUCCESS",candidate_raw=pay)
        self.assertEqual(done["state"],"COMPLETE_PRIVATE_REVIEW_REQUIRED")
        self.assertEqual(len(done["history"]),28);self.assertTrue(all(x in done["history"] for x in self.g["attempts"]))
        self.assertFalse(done["activation_allowed"])
    def test_fence_cooldown_and_wrong_history_fail(self):
        bad=deepcopy(self.g);bad["attempts"][0]["state"]="claimed"
        with self.assertRaises(ValueError):self.plan(self.state,bad)
        bad=deepcopy(self.g);bad["bucket_times"][1]["not_before_utc"]="infinity"
        self.assertEqual(self.plan(self.state,bad)["status"],"HOLD_INDEFINITE_PROVIDER_DEADLINE")
        bad=deepcopy(self.g);bad["reserved"]=True
        self.assertTrue(self.plan(self.state,bad)["status"].startswith("HOLD"))
        with self.assertRaises(ValueError):a.plan(self.state,self.g,self.now,(self.now+timedelta(hours=1)).isoformat(),automatic_approved=True)
        self.assertEqual(self.plan(now=self.now+timedelta(days=1))["status"],"HOLD_MOSCOW_DATE_ROLLOVER_REVIEW_NEW_CYCLE")
    def test_known_errors_one_new_generation_no_401_or_unknown_retry(self):
        p=self.plan();after=self.advance_gate(self.g,p,self.now,n=1,outcome="limited")
        s=a.finish(self.state,p,after,self.now,"HTTP_429",retry_after=120)
        self.assertEqual(s["retries"],1)
        self.assertGreaterEqual(a.utc(s["due_at"]),self.now+timedelta(seconds=1800))
        later=self.now+timedelta(seconds=1801);p2=self.plan(s,after,later)
        self.assertNotEqual(p2["requests"][0]["request"],p["requests"][0]["request"])
        after2=self.advance_gate(after,p2,later,n=1,outcome="limited")
        self.assertEqual(a.finish(s,p2,after2,later,"HTTP_429")["state"],"HOLD_ERROR_NO_RETRY")
        uncertain=self.advance_gate(self.g,p,self.now,n=1,outcome="uncertain")
        self.assertEqual(a.finish(self.state,p,uncertain,self.now,"HTTP_401")["state"],"HOLD_ERROR_NO_RETRY")
        self.assertEqual(a.finish(self.state,p,uncertain,self.now,"UNKNOWN_TRANSPORT")["state"],"HOLD_ERROR_NO_RETRY")
        known=self.advance_gate(self.g,p,self.now,n=1)
        self.assertEqual(a.finish(self.state,p,known,self.now,"KNOWN_5XX")["retries"],1)
    def test_journal_crash_hold_and_no_replay(self):
        p=self.plan()
        with tempfile.TemporaryDirectory() as path:
            with a.Journal(path) as j:
                with self.assertRaises(BlockingIOError):a.Journal(path)
                j.begin(p);self.assertEqual(j.unresolved(),[p["plan_sha256"]+".intent"])
            with a.Journal(path) as j:
                with self.assertRaises(ValueError):j.begin(p)
                j.complete(p,"HOLD_ERROR_NO_RETRY","e"*64);self.assertEqual(j.unresolved(),[])
                with self.assertRaises(FileExistsError):j.begin(p)
    def test_historical_baseline_adapter_requires_exact_pin(self):
        _,entries,meta,_=group.network_scope(self.tree,self.cards,self.cols,g.DAYS)
        data,cover=group.parse_network({"data":[g.row(c,d,meta) for c in self.cards[:11] for d in g.DAYS]},entries,meta,g.DAYS)
        raw=r.enc(dict(format=group.FORMAT,kind="NETWORK_SCOPED_REVENUE_ONLY",publication_allowed=False,
            account=self.g["account"],revision=self.g["revision"],days=data,coverage=cover))
        adapted=a.historical_baseline(raw,a.sha(raw),self.cards,self.state["dates"],self.g["account"],self.g["revision"])
        self.assertEqual(sum(len(x) for x in r.decode(adapted)["days"].values()),22)
        with self.assertRaises(ValueError):a.historical_baseline(raw,"a"*64,self.cards,self.state["dates"],self.g["account"],self.g["revision"])

class Pg(unittest.TestCase):
    @classmethod
    def setUpClass(cls):host.Gate.setUpClass()
    def sql(self,s):return host.Gate.sql(self,s)
    def _make_arm(self,*x):return host.Gate._make_arm(self,*x)
    def setUp(self):
        host.Gate.setUp(self)
        for method in r.FOUR:
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",
                    (self.account,str(uuid4()),str(uuid4()),method))
        q.query("UPDATE "+q.Q+"method SET not_before=clock_timestamp()+interval '10 minutes' WHERE bucket='olap'")
    def read(self):
        sql=a.inspect_sql(self.commit);prefix,rest=sql.split("SELECT jsonb_build_object",1);body,end=rest.rsplit(";\n",2)[:2]
        conn=q.psycopg2.connect(host=q.SOCKET,port=q.PORT,dbname=q.DB,user="postgres")
        try:
            conn.autocommit=True
            with conn.cursor() as cur:
                cur.execute(prefix);cur.execute("SELECT jsonb_build_object"+body)
                ret,=cur.fetchone();cur.execute(end);return ret
        finally:conn.close()
    def test_actual_pg17_held16_cooldown_readonly_no_mutation(self):
        before=self.read();now=datetime.now(timezone.utc)
        self.assertTrue(before["same"] and before["held"] and not before["reserved"])
        self.assertEqual(len(before["attempts"]),16)
        state=a.start_state(before,now,"a"*64,"b"*64,m.HOURLY,"c"*64)
        decision=a.plan(state,before,now,(now+timedelta(hours=1)).isoformat())
        self.assertEqual(decision["status"],"WAIT_DURABLE_COOLDOWN")
        self.assertGreaterEqual(a.utc(decision["due_at"]),now+timedelta(seconds=590))
        after=self.read();self.assertEqual(after["snapshot"],before["snapshot"])
        self.assertEqual(after["attempts"],before["attempts"])
