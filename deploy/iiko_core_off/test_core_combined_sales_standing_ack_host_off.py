"""Synthetic held38 refresh host scope and exact worker SQL/argv parity."""
import unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from types import SimpleNamespace
import core_combined_sales_standing_ack_host_off as h
import core_combined_sales_standing_ack_runtime_off as w
import core_network_revenue_release as r
class Contract(unittest.TestCase):
    def setUp(self):
        self.t=datetime.now(timezone.utc);self.pin="a"*64;self.cards=[]
        for i in range(14):
            c=dict(key=str(i),name="Restaurant "+str(i),code=str(i))
            import json
            c["digest"]=r.sha(json.dumps([c["key"],c["name"],c["code"]],separators=(",",":"),ensure_ascii=False).encode());self.cards.append(c)
        self.d=dict(account=str(uuid4()),revision=str(uuid4()),network_index_sha256=self.pin,held_snapshot_sha256=self.pin)
        self.c=dict(legacy_sha="b"*40);self.ix=dict(reconciliation_index_sha256=self.pin)
        self.commit=dict(account=self.d["account"],new_revision=self.d["revision"],diagnostic_map=dict(selected=self.cards[0]),credential_fingerprint=self.pin,database_oid=5)
        self.rows=sorted([dict(request=str(uuid4()),digest=r.sha(str(i).encode()),method=r.FOUR[i%4],lane="sales",state="complete",limited_recorded=False) for i in range(38)],key=lambda x:x["request"])
    def test_exact_thirty_scope_and_sql_parity(self):
        s=h.scope_record(r,self.c,self.commit,self.d,self.cards,self.ix,{},*([self.pin]*5),self.t.isoformat(),(self.t+timedelta(hours=1)).isoformat(),"fixture-owner-ref",self.pin,dict(local_extra_roots=False,checked_at=self.t.isoformat(),ca_sha256=self.pin),dict(dns_only=True,host="api-ru.iiko.services",port=443,selected_ipv4="8.8.8.8",public_ipv4=["8.8.8.8"],checked_at=self.t.isoformat()),self.t)
        s["historical_fence_sha256"]=self.pin;s["prior_held38_snapshot_sha256"]=self.pin
        self.assertEqual(h.validate_scope(r,s,self.c,self.d,self.cards,self.ix,{},self.pin,self.pin,self.pin,self.t),s)
        for k,v in (("max_calls",7),("max_generations",2),("exact_paths",list(r.FOUR))):
            with self.assertRaises(ValueError):h.validate_scope(r,dict(s,**{k:v}),self.c,self.d,self.cards,self.ix,{},self.pin,self.pin,self.pin,self.t)
        seed=dict(same=True,held=True,reserved=False,account=self.d["account"],revision=self.d["revision"],snapshot=self.pin,attempts=self.rows)
        self.assertEqual(h.release_review_sql(r,self.commit,seed),w.release_review_sql(self.commit,seed))
    def test_actual_argv_policy_destination_matches(self):
        a=h.args_for(dict(work="/root/fixture",bridge="/root/bridge"),SimpleNamespace(SOCKET="fixture-socket"),dict(collector="sha256:fixture"),"/root/code","/root/policy","/root/ca","/root/state","/root/credential","/dev/shm/egress","/root/ack","fixture",self.pin)
        self.assertEqual(a[-3:],["--serve","/qualification/combined-standing-policy.json",self.pin])
        self.assertIn("type=bind,src=/root/policy,dst=/qualification/combined-standing-policy.json,readonly",a)
        self.assertIn("type=bind,src=/root/ack,dst=/handoff-ack,readonly",a)
if __name__=="__main__":unittest.main()
