import unittest,tempfile,os
from pathlib import Path
from datetime import datetime,timedelta,timezone
from uuid import uuid4
import core_standing_supervisor_off as m
class Supervisor(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2027,1,1,20,30,tzinfo=timezone.utc);self.a=dict(format=m.FORMAT,account=str(uuid4()),revision=str(uuid4()),credential_fingerprint="a"*64,company_fingerprint="b"*64,binding_sha256="c"*64,owner_reference="actual-owner-ref",owner_source_sha256="d"*64,approved_at=self.t.isoformat(),active_until=None,revoked=False,same_triplet=True,all_known_other_callers_fenced=True,unknown_external_callers_accepted=True,remaining_capacity_unknown=True,exact_stages=list(m.PATHS),limits=list(m.PACING),max_calls_per_cycle=6,max_calls_rolling_hour=24,no_provider_writes=True,no_stoplists=True,no_telegram=True,no_extra_history=True,allow_known_finite_429_new_generation=True,scoped_reader_only=True,allow_live_scoped_reader_transfer=False)
        self.g=dict(**{k:self.a[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256")},snapshot="e"*64,held=False,reserved=False,same=True,attempt_count=38,account_due=self.t.isoformat(),bucket_due={k:self.t.isoformat() for k in m.BUCKETS},rolling_hour_attempts=0)
        self.s=m.initial(self.a,self.g,self.t)
    def test_rollover_no_stop_and_unique_intents(self):
        first,it=m.begin(self.a,self.s,self.g,self.t);need=m.decide(self.a,first,self.g,self.t)
        self.assertEqual(need["action"],"HOLD_UNRESOLVED")
        close=self.result(first,it)
        ack=self.ack(close);after=m.close(self.a,first,close,ack,self.t+timedelta(minutes=11))
        newg=dict(self.g,snapshot=close["after_snapshot_sha256"],attempt_count=44)
        before_midnight=self.t+timedelta(minutes=20)
        dec=m.decide(self.a,after,newg,before_midnight);self.assertEqual(dec["action"],"WAIT_MOSCOW_ROLLOVER")
        self.assertEqual(m.result_health(after,dec)["service"],"ON")
        next_time=m.midnight(before_midnight);new,it2=m.begin(self.a,after,newg,next_time)
        self.assertEqual(it2["days"],["2027-01-01","2027-01-02"])
        self.assertFalse(set(x["request"] for x in it["requests"])&set(x["request"] for x in it2["requests"]))
    def result(self,s,it,**kw):
        q=dict(intent_sha256=m.sha(m.enc(it)),before_snapshot_sha256=s["expected_snapshot"],new_attempts=6,attempt_count=s["attempt_count"]+6,after_snapshot_sha256="f"*64,worker_result_sha256="1"*64,unreserved=True,held=False,outcome="SUCCESS",coverage={"present":22,"unknown":6})
        q.update(kw);return q
    def ack(self,q):return dict(result_sha256=q["worker_result_sha256"],normalized_sha256="2"*64,stage_result_sha256="3"*64,publication_allowed=False)
    def test_finite_429_new_cycle_only(self):
        s,it=m.begin(self.a,self.s,self.g,self.t)
        q=self.result(s,it,outcome="KNOWN_LIMITED_429",new_attempts=1,attempt_count=39,limited_recorded=True,next_not_before=(self.t+timedelta(minutes=20)).isoformat())
        after=m.close(self.a,s,q,None,self.t);g=dict(self.g,snapshot=q["after_snapshot_sha256"],attempt_count=39)
        self.assertEqual(m.decide(self.a,after,g,self.t)["action"],"WAIT_MOSCOW_ROLLOVER")
        g["account_due"]=q["next_not_before"]
        later=m.midnight(self.t);_,new=m.begin(self.a,after,g,later)
        self.assertNotEqual(new["requests"][0]["request"],it["requests"][0]["request"])
        q["next_not_before"]="infinity";after=m.close(self.a,s,q,None,self.t);self.assertEqual(after["phase"],"HOLD")
    def test_no_retry_unknown_or_missing_ack_or_capacity(self):
        s,it=m.begin(self.a,self.s,self.g,self.t)
        for q in (self.result(s,it,outcome="UNKNOWN_TIMEOUT",unreserved=False,held=True),self.result(s,it)):
            after=m.close(self.a,s,q,None,self.t);self.assertEqual(after["phase"],"HOLD")
        g=dict(self.g,attempt_count=995);s2=m.initial(self.a,g,self.t)
        self.assertEqual(m.decide(self.a,s2,g,self.t)["action"],"HOLD_LEDGER_CAPACITY")
        g=dict(self.g,rolling_hour_attempts=22);self.assertEqual(m.decide(self.a,self.s,g,self.t)["action"],"WAIT_ROLLING_BUDGET")
        self.assertEqual(m.decide(dict(self.a,revoked=True),self.s,self.g,self.t)["action"],"HOLD_AUTHORITY")
    @unittest.skipUnless(os.geteuid()==0,"disposable root fixture")
    def test_loop_remains_on_and_never_replays_worker_error(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);os.chmod(d,0o700);calls=[];health=[]
            def run(it):calls.append(it);raise RuntimeError("fixture")
            with m.StateJournal(d) as j:
                loop=m.SupervisorLoop(j,lambda:self.a,lambda:self.g,run,health.append,clock=lambda:self.t)
                self.assertEqual(loop.step()["action"],"HOLD_UNRESOLVED")
                self.assertEqual(loop.step()["action"],"HOLD_UNRESOLVED")
                self.assertEqual(len(calls),1);self.assertEqual(health[-1]["service"],"ON")
    @unittest.skipUnless(os.geteuid()==0,"disposable root fixture")
    def test_durable_journal_crash_orphan_holds(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);os.chmod(d,0o700)
            with m.StateJournal(d) as j:
                self.assertIsNone(j.read());j.commit(None,self.s)
                s,it=m.begin(self.a,self.s,self.g,self.t);j.commit(self.s,s);self.assertEqual(j.read(),s)
            with m.StateJournal(d) as j:
                self.assertEqual(m.decide(self.a,j.read(),self.g,self.t)["action"],"HOLD_UNRESOLVED")
                p=d/"2-orphan.event";p.write_text("orphan");os.chmod(p,0o400)
                with self.assertRaises(ValueError):j.read()
if __name__=="__main__":unittest.main()
