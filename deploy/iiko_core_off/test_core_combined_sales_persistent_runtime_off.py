"""Disposable PG17.12 actual GateCore and isolated TLS; accelerate ONLY fixture clock gates."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,socket,ssl,threading,unittest,os,tempfile,hashlib
from datetime import datetime,timedelta,timezone,date,time as fixture_wall_time
from unittest.mock import patch
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from uuid import uuid4
import core_combined_sales_persistent_runtime_off as a
import core_combined_sales_persistent_relay_off as relay
from utils import iiko_shared_admission as admission
import time
import core_held20_standing_runtime_off as u
import core_network_revenue_release as r
import test_core_automatic_runtime_off as old
import test_core_network_revenue_host as host
import test_core_network_receipt_metrics as metric
import test_qualification as q
from utils import iiko_sales as sales

@contextmanager
def local(cert,key,cards,mode):
    calls=[];bad=[]
    name,code,hour,pay="Department","Department.Code","Fixture.Hour","Fixture.Pay"
    cols=[dict(name=sales.DAY_FIELD,displayName="Date",canFilter=True,canGroup=True),
          dict(name=name,displayName="Department",canFilter=True,canGroup=True),
          dict(name=code,displayName="Department code",canFilter=True,canGroup=True),
          dict(name=sales.NET_FIELD,displayName="Revenue",canAggregate=True),
          dict(name=hour,displayName="Opening hour",canGroup=True),dict(name=pay,displayName="Payment method",canGroup=True)]
    if mode!="missing":cols += [dict(name=metric.CHECKS,displayName="Receipt count",canAggregate=True),dict(name=metric.DISCOUNT,displayName="Discount sum",canAggregate=True)]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            status=200
            try:
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append(self.path)
                if self.path==r.FOUR[0]:assert payload==q.VALUES;result={"token":"fixture-token-"+str(calls.count(r.FOUR[0]))}
                else:
                    assert self.headers["Authorization"]=="Bearer fixture-token-"+str(calls.count(r.FOUR[0]))
                    if self.path==r.FOUR[1]:assert payload=={};result=[{"children":[dict(type="DEPARTMENT",name=c["name"],code=c["code"]) for c in cards]}]
                    elif self.path==r.FOUR[2]:assert payload=={"reportType":"SALES"};result=cols
                    elif self.path==r.FOUR[3]:
                        assert payload["reportType"]=="SALES" and payload["buildSummary"] is False
                        first=calls.count(r.FOUR[3])%2==1
                        assert payload["groupByRowFields"]==[sales.DAY_FIELD,name,code,hour]+([pay] if first else [])
                        assert payload["aggregateFields"]==[sales.NET_FIELD,metric.CHECKS]+([] if first else [metric.DISCOUNT])
                        f=payload["filters"];assert f[1]==dict(name=name,filterType="IncludeValues",values=sorted(c["name"] for c in cards))
                        assert f[2]==dict(name=code,filterType="IncludeValues",values=sorted(c["code"] for c in cards))
                        start=date.fromisoformat(f[0]["from"]);end=date.fromisoformat(f[0]["to"]);assert end-start==timedelta(days=2)
                        result={"data":[]}
                        for c in cards[:11]:
                            for i in (0,1):
                                row={sales.DAY_FIELD:(start+timedelta(days=i)).isoformat(),name:c["name"],code:c["code"],hour:12,sales.NET_FIELD:100,metric.CHECKS:3}
                                row[pay if first else metric.DISCOUNT]="Cash" if first else 5
                                result["data"].append(row)
                        if mode=="503" and not first:status=503;result={}
                    else:raise ValueError
            except Exception:bad.append(True);status=400;result={}
            raw=json.dumps(result).encode();self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
    srv=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key);srv.socket=tls.wrap_socket(srv.socket,server_side=True)
    thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    original=socket.create_connection
    def connect(address,*args,**kwargs):
        assert address==("api-ru.iiko.services",443)
        return original(("127.0.0.1",srv.server_port),*args,**kwargs)
    try:yield calls,bad,connect
    finally:srv.shutdown();srv.server_close();thread.join(3)

class Runtime(unittest.TestCase):
    def test_policy_specific_bound_supports_preserved_history(self):
        # 1000 bounded durable rows fit the policy-specific cap; old 16KiB
        # cap was too small for 56 actual attempts plus policy/roster.
        rows=[dict(digest=hashlib.sha256(str(i).encode()).hexdigest(),request=str(uuid4()),method="/api/reporting/v1/olap/get",lane="sales",state="complete",limited_recorded=False) for i in range(1000)]
        with tempfile.TemporaryDirectory() as td:
            from pathlib import Path
            f=Path(td)/"standing-policy.json"
            payload=dict(prior_rows=rows,roster_fixture="x"*5000)
            raw=json.dumps(payload,separators=(",",":")).encode()
            assert 16384<len(raw)<a.POLICY_MAX_BYTES==relay.POLICY_MAX_BYTES
            f.write_bytes(raw);f.chmod(0o400);pin=hashlib.sha256(raw).hexdigest()
            assert a.read_policy(f,pin)==payload and relay.read_policy(f,pin,os.getuid())==payload
            for read in (a.read_policy,lambda p,h:relay.read_policy(p,h,os.getuid())):
                with __import__("unittest").TestCase().assertRaises(Exception):read(f,"0"*64)
            f.chmod(0o600);over=b" "*(a.POLICY_MAX_BYTES+1);f.write_bytes(over)
            for read in (a.read_policy,lambda p,h:relay.read_policy(p,h,os.getuid())):
                with __import__("unittest").TestCase().assertRaises(Exception):read(f,hashlib.sha256(over).hexdigest())

    @classmethod
    def setUpClass(cls):old.Runtime.setUpClass()
    def sql(self,s):return old.Runtime.sql(self,s)
    def _make_arm(self,*x):return old.Runtime._make_arm(self,*x)
    def raw_sql(self,s):return old.Runtime.raw_sql(self,s)
    def read(self):return old.Runtime.read(self)
    def setUp(self):
        old.Runtime.setUp(self)
        # Multi-cycle integration is independent of CI execution time. The
        # runtime's real midnight gate is restored in the separate test below.
        fixture_boundary=patch.object(a,"wall_time",SimpleNamespace(min=fixture_wall_time(12)))
        fixture_boundary.start();self.addCleanup(fixture_boundary.stop)
        for method in list(r.FOUR)*4+list(a.PATHS):
            q.query("INSERT INTO "+q.Q+"attempt(account,request,owner,lane,method,state) VALUES(%s,%s,%s,'sales',%s,'complete')",(self.account,str(uuid4()),str(uuid4()),method))
        self.seed=self.read()
    def release(self):
        sql=a.release_review_sql(self.commit,self.seed);review=self.raw_sql(sql);self.assertEqual(self.read()["snapshot"],self.seed["snapshot"])
        self.assertEqual(self.raw_sql(sql[:-len("ROLLBACK;\n")]+"COMMIT;\n"),review);return self.read()
    def arm(self,released):
        prior=self.make_arm();base=prior.base;expiry=a.now()+timedelta(minutes=60)
        class View:
            def __getattr__(this,k):
                extra={"cards":tuple(self.cards),"department":None,"doc":dict(prior_rows=released["attempts"],released_snapshot_sha256=released["snapshot"],max_generations=2,prior_recent=[dict(count=38,completed_at=(a.now()-timedelta(hours=2)).isoformat())]),"pin":"d"*64,"expires":expiry,"standing":dict(active_until=None,max_calls_rolling_hour=24)}
                if k in extra:return extra[k]
                return getattr(base,k)
            cycle_started=False
            def current(this,require_day=a.Arm.current.__defaults__[0]):
                if require_day and not this.cycle_started:raise ValueError("DAY_NOT_FROZEN")
                base.current()
            def control(this):return "RUN"
            def start_cycle(this,t):this.cycle_started=True;base.current()
        return View()
    def run_case(self,mode):
        released=self.release();arm=self.arm(released);waits=[];expired=[]
        def advance_fixture_ONLY(seconds):
            # Real GateCore records the 600-second bucket. Only disposable PG
            # test rows are advanced so CI does not sleep 10 minutes.
            remaining=q.query("SELECT extract(epoch from not_before-clock_timestamp()) FROM "+q.Q+"method WHERE bucket='olap'")[0][0]
            waits.append(remaining if remaining is not None else -1)
            if remaining is not None and remaining>=590 and not expired:
                # Force expiry only in isolated fixture token registry; the
                # actual old registry purges at monotonic+300 sec.
                key=admission._token_digest("fixture-token-1");scope,_=admission._TOKENS[key];admission._TOKENS[key]=(scope,time.monotonic()-1)
                with self.assertRaises(admission.AdmissionBlocked):admission._bind_token("fixture-token-1",scope)
                expired.append(True)
            q.query("UPDATE "+q.Q+"account SET not_before='-infinity'")
            q.query("UPDATE "+q.Q+"method SET not_before='-infinity'")
        with u.Journal(self.state) as j,local(self.cert,self.key,self.cards,mode) as (calls,bad,connect):
            runner=a.Runner(arm,dict(q.VALUES),connect,j)
            with u.enabled(),runner.store.batch():
                outcome=runner.step(advance_fixture_ONLY)[0]
                self.assertFalse(bad);after=runner.store.rehold_clean(runner.expected);self.assertTrue(after["held"]);self.assertFalse(after["reserved"])
                self.assertTrue(all(x in after["history"] for x in released["attempts"]));self.assertFalse(j.unresolved())
                if mode=="missing":self.assertEqual(calls,list(r.FOUR[:3]));self.assertEqual(len(after["history"]),41)
                else:self.assertEqual(calls,list(a.PATHS));self.assertEqual(len(after["history"]),44);self.assertTrue(any(x>=590 for x in waits));self.assertTrue(expired)
        result=json.loads(next(self.state.glob("*.result")).read_bytes())
        return outcome,result
    def test_local_store_bootstrap_day_neutral_provider_day_explicit(self):
        self.assertIs(a.Arm.current.__defaults__[0],False)
        released=self.release();arm=self.arm(released);store=a.Store(arm,arm.doc["prior_rows"])
        with u.enabled(),store.batch():
            self.assertEqual(len(store.read()["history"]),38)
            with self.assertRaises(ValueError):arm.current(require_day=True)
            arm.start_cycle(a.now());arm.current(require_day=True)
    def test_exact_six_calls_refreshes_expired_local_token(self):
        outcome,result=self.run_case("ok");self.assertEqual(outcome,"PRIVATE_COMBINED_METRICS_STAGED")
        doc=json.loads(next(self.state.glob("*.candidate")).read_bytes());self.assertEqual((doc["present_point_days"],doc["unknown_point_days"],doc["hourly_matched_point_days"],doc["payment_matched_point_days"]),(22,6,22,22))
        self.assertFalse(doc["publication_allowed"]);self.assertFalse(doc["metrics_qualified"])
        partial=json.loads(next(self.state.glob("*.payment-partial")).read_bytes());self.assertTrue(all(x["hour_checks"] is x["hour_discount"] is x["payment_checks"] is None for ds in partial["days"].values() for d in ds.values() for x in d["rows"]))
    def test_metadata_absent_stops_before_olap(self):
        outcome,result=self.run_case("missing");self.assertEqual(outcome,"STOP_ERROR_NO_RETRY");self.assertEqual(result["outcome"],"METRIC_METADATA_HOLD_NO_OLAP")
        self.assertFalse(list(self.state.glob("*.candidate")));self.assertFalse(list(self.state.glob("*.payment-partial")))
    def test_second_503_no_retry(self):
        outcome,result=self.run_case("503");self.assertEqual(outcome,"STOP_ERROR_NO_RETRY");self.assertEqual(result["http_status"],503);self.assertFalse(list(self.state.glob("*.candidate")));self.assertEqual(len(list(self.state.glob("*.payment-partial"))),1)
    def test_two_generations_preserve_distinct_attempt_history(self):
        released=self.release();arm=self.arm(released)
        def advance_fixture_ONLY(seconds):
            q.query("UPDATE "+q.Q+"account SET not_before='-infinity'")
            q.query("UPDATE "+q.Q+"method SET not_before='-infinity'")
        with u.Journal(self.state) as j,local(self.cert,self.key,self.cards,"ok") as (calls,bad,connect):
            runner=a.Runner(arm,dict(q.VALUES),connect,j)
            with u.enabled(),runner.store.batch():
                self.assertEqual(runner.step(advance_fixture_ONLY)[0],"PRIVATE_COMBINED_METRICS_STAGED")
                self.assertEqual(runner.step(advance_fixture_ONLY)[0],"WAIT_DURABLE_COOLDOWN")
                advance_fixture_ONLY(0);runner.next=a.now()
                with self.assertRaises(ValueError):runner.step(advance_fixture_ONLY)
                # Fixture-only artificial time advance changes persisted cooldown hashes;
                # actual worker must never update expected snapshot outside a completed cycle.
                runner.expected=runner.store.read()["snapshot"]
                self.assertEqual(runner.step(advance_fixture_ONLY)[0],"PRIVATE_COMBINED_METRICS_STAGED")
                self.assertEqual(runner.step(advance_fixture_ONLY)[0],"STOP_BOUNDED_POLICY")
                after=runner.store.rehold_clean(runner.expected)
                self.assertTrue(after["held"]);self.assertEqual(len(after["history"]),50)
                self.assertTrue(all(x in after["history"] for x in released["attempts"]))
                self.assertEqual(len(calls),12);self.assertEqual(calls,list(a.PATHS)*2);self.assertFalse(bad)
                self.assertEqual(len(list(self.state.glob("*.result"))),2);self.assertFalse(j.unresolved())
    def test_moscow_rollover_waits_without_provider_or_attempt(self):
        released=self.release();arm=self.arm(released)
        t=a.now().astimezone(ZoneInfo("Europe/Moscow")).replace(hour=23,minute=55,second=0,microsecond=0).astimezone(timezone.utc)
        with u.Journal(self.state) as j,local(self.cert,self.key,self.cards,"ok") as (calls,bad,connect):
            runner=a.Runner(arm,dict(q.VALUES),connect,j)
            with u.enabled(),runner.store.batch(),patch.object(a,"wall_time",fixture_wall_time),patch.object(a,"now",return_value=t),patch.object(a.runtime,"due",return_value=t):
                state,due=runner.step()
                self.assertEqual(state,"WAIT_MOSCOW_ROLLOVER")
                self.assertEqual(due,t+timedelta(minutes=5))
                self.assertEqual(calls,[]);self.assertEqual(len(runner.store.read()["history"]),38)
                self.assertFalse(j.unresolved())
    def test_missing_ack_stops_before_new_generation(self):
        released=self.release();arm=self.arm(released);called=[]
        def advance_fixture_ONLY(seconds):
            q.query("UPDATE "+q.Q+"account SET not_before='-infinity'")
            q.query("UPDATE "+q.Q+"method SET not_before='-infinity'")
        with u.Journal(self.state) as j,local(self.cert,self.key,self.cards,"ok") as (calls,bad,connect):
            runner=a.Runner(arm,dict(q.VALUES),connect,j,handoff_wait=lambda batch,sha:called.append((batch,sha)) or False)
            with u.enabled(),runner.store.batch():
                self.assertEqual(runner.step(advance_fixture_ONLY)[0],"STOP_HANDOFF_ACK_HOLD_NO_REPLAY")
                self.assertEqual(len(calls),6);self.assertEqual(len(called),1);self.assertEqual(called[0][0],0);self.assertEqual(len(called[0][1]),64)
                after=runner.store.rehold_clean(runner.expected);self.assertTrue(after["held"]);self.assertEqual(len(after["history"]),44)
                self.assertFalse(j.unresolved())
    def test_relay_refresh_and_second_olap(self):
        w=relay.Window(1,2000)
        for t in (100,103,106,109):self.assertGreater(w.allowed(t),t)
        with self.assertRaises(ValueError):w.allowed(708)
        self.assertGreater(w.allowed(709),709);self.assertGreater(w.allowed(712),712);self.assertEqual(w.total,6)
        with self.assertRaises(ValueError):w.allowed(713)
        w=relay.Window(2,4000)
        for t in (100,103,106,109,709,712):self.assertGreater(w.allowed(t),t)
        with self.assertRaises(ValueError):w.allowed(1311)
        for t in (1312,1315,1318,1321,1921,1924):self.assertGreater(w.allowed(t),t)
        self.assertEqual(w.total,12)
if __name__=="__main__":unittest.main()
