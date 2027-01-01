import unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from types import SimpleNamespace
import core_combined_sales_persistent_host_off as h
import core_combined_sales_persistent_runtime_off as w
import core_standing_supervisor_off as standing
import core_network_revenue_release as r
class Contract(unittest.TestCase):
    def setUp(self):
        self.t=datetime.now(timezone.utc);self.pin="a"*64;self.cards=[]
        for i in range(14):
            c=dict(key=str(i),name="Restaurant "+str(i),code=str(i))
            import json
            c["digest"]=r.sha(json.dumps([c["key"],c["name"],c["code"]],separators=(",",":"),ensure_ascii=False).encode());self.cards.append(c)
        self.d=dict(account=str(uuid4()),revision=str(uuid4()),credential_fingerprint=self.pin,company_fingerprint=self.pin,binding_sha256=self.pin,network_index_sha256=self.pin,held_snapshot_sha256=self.pin,initial_count=50)
        self.c=dict(legacy_sha="b"*40);self.ix=dict(reconciliation_index_sha256=self.pin)
        self.commit=dict(account=self.d["account"],new_revision=self.d["revision"],diagnostic_map=dict(selected=self.cards[0]),credential_fingerprint=self.pin,database_oid=5)
        self.rows=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(50)],key=lambda x:x["request"])
        self.a=dict(format=standing.FORMAT,**{k:self.d[k] for k in ("account","revision","credential_fingerprint","company_fingerprint","binding_sha256")},owner_reference="fixture-standing-owner",owner_source_sha256=self.pin,approved_at=self.t.isoformat(),active_until=None,revoked=False,same_triplet=True,all_known_other_callers_fenced=True,unknown_external_callers_accepted=True,remaining_capacity_unknown=True,exact_stages=list(standing.PATHS),limits=list(standing.PACING),max_calls_per_cycle=6,max_calls_rolling_hour=24,no_provider_writes=True,no_stoplists=True,no_telegram=True,no_extra_history=True,allow_known_finite_429_new_generation=False,scoped_reader_only=True,allow_live_scoped_reader_transfer=False)
    def test_exact_persistent_scope_and_dynamic_sql(self):
        a=self.a;ap=standing.current_authority(a,self.t)
        s=h.scope_record(r,self.c,self.commit,self.d,self.cards,self.ix,{},*([self.pin]*4),a,ap,self.t.isoformat(),a["owner_reference"],self.pin,dict(local_extra_roots=False,checked_at=self.t.isoformat(),ca_sha256=self.pin),dict(dns_only=True,host="api-ru.iiko.services",port=443,selected_ipv4="8.8.8.8",public_ipv4=["8.8.8.8"],checked_at=self.t.isoformat()),self.t,standing)
        s["historical_fence_sha256"]=self.pin;s["prior_held_snapshot_sha256"]=self.pin
        self.assertEqual(h.validate_scope(r,s,self.c,self.d,self.cards,self.ix,{},self.pin,self.pin,self.pin,self.t,standing),s)
        self.assertEqual(s["max_generations"],158)
        for k,v in (("initial_count",38),("max_generations",2),("exact_paths",list(r.FOUR))):
            with self.assertRaises(ValueError):h.validate_scope(r,dict(s,**{k:v}),self.c,self.d,self.cards,self.ix,{},self.pin,self.pin,self.pin,self.t,standing)
        seed=dict(same=True,held=True,reserved=False,account=self.d["account"],revision=self.d["revision"],snapshot=self.pin,attempts=self.rows)
        self.assertEqual(h.release_review_sql(r,self.commit,seed),w.release_review_sql(self.commit,seed))
    def test_actual_argv_control_and_ack_mounts(self):
        a=h.args_for(dict(work="/root/fixture",bridge="/root/bridge"),SimpleNamespace(SOCKET="fixture-socket"),dict(collector="sha256:fixture"),"/root/code","/root/policy","/root/ca","/root/state","/root/credential","/dev/shm/egress","/root/ack","/root/control","fixture",self.pin)
        self.assertEqual(a[-3:],["--serve","/qualification/combined-standing-policy.json",self.pin])
        for x in ("type=bind,src=/root/policy,dst=/qualification/combined-standing-policy.json,readonly","type=bind,src=/root/ack,dst=/handoff-ack,readonly","type=bind,src=/root/control,dst=/standing-control,readonly"):self.assertIn(x,a)
    def test_initial_due_wait_preserves_infinity(self):
        q=dict(account_not_before_utc=self.t.isoformat(),observed_at_utc=self.t.isoformat(),bucket_times=[dict(not_before_utc=(self.t+timedelta(seconds=600)).isoformat())])
        self.assertEqual(h.initial_due(r,q),self.t+timedelta(seconds=600))
        q["bucket_times"][0]["not_before_utc"]="infinity";self.assertEqual(h.initial_due(r,q),datetime.max.replace(tzinfo=timezone.utc))
if __name__=="__main__":unittest.main()
