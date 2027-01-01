import unittest
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import core_sidecar_transition_contract_off as c
class Transition(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2027,1,2,0,0,tzinfo=timezone.utc);self.exp=self.t+timedelta(minutes=20)
        self.old=[dict(id=str(i)*64,name=n,image="sha256:"+"a"*64,inspect_sha256=str(i+3)*64,mounts_sha256=str(i+6)*64) for i,n in enumerate((c.PRIMARY,c.READER,c.SIDE),1)]
        m=[dict(type="bind",source="/mnt/wokker-db-secure/employee-old/file"+str(i),destination="/run/fixture/file"+str(i),rw=False) for i in range(33)]
        m+=[dict(type="bind",source="/mnt/wokker-db-secure/employee-sales-old/runtime.py",destination="/run/public_employee_full_sales_runtime.py",rw=False),dict(type="bind",source="/mnt/wokker-db-secure/employee-sales-old/portal-code",destination="/run/sales-full-portal-code",rw=False)]
        self.before=dict(name=c.SIDE,image=self.old[2]["image"],config_sha256="b"*64,host_sha256="c"*64,mounts=m,source_files={"fixture":"a"*64},source_review_sha256="d"*64)
        self.after=deepcopy(self.before);self.after["mounts"][-1]["source"]="/mnt/wokker-db-secure/employee-sales-static-v2/portal-code";self.after["source_files"]={"/mnt/wokker-db-secure/employee-sales-static-v2/portal-code/native_gateway.py":"e"*64};self.after["source_review_sha256"]="f"*64
        self.new=deepcopy(self.old);self.new[2].update(id="e"*64,inspect_sha256="f"*64,mounts_sha256="a"*64)
        self.doc=c.review(self.old,self.before,self.after,"a"*64,"b"*64,"owner-approval-ref",self.t,self.exp)
    def idle(self,doc):
        return dict(standing_policy_sha256=doc["standing_policy_sha256"],ledger_identity_sha256=doc["ledger_identity_sha256"],ledger_snapshot_sha256="1"*64,history_sha256="2"*64,attempts_total=62,unresolved=0,reserved=False,held=False,worker_idle=True,relay_idle=True,relay_completed_streams=6,seen_request_sha256=c.sha(doc))
    def test_exact_pause_switch_resume_keeps_provider_and_peers_bound(self):
        d=c.request_pause(self.doc,self.t)
        self.assertTrue(c.provider_gate(d,0,self.t))  # raced existing cycle can finish; old side stays
        self.assertEqual(c.observe(d,self.old,self.t),d)
        with self.assertRaises(ValueError):c.observe(d,self.old[:2],self.t)
        idle=self.idle(d);q=c.quiesce(d,idle,self.t)
        self.assertFalse(any(c.provider_gate(q,i,self.t) for i in range(6)))
        w=c.begin_switch(q,self.t);self.assertEqual(c.observe(w,self.old[:2],self.t),w)
        with self.assertRaises(ValueError):c.observe(w,self.new,self.t)
        self.assertEqual(c.observe(w,self.new,self.t,self.after),w)
        self.assertFalse(c.provider_gate(w,0,self.t))
        v=c.verify_new(w,self.new,self.after,idle,self.t)
        self.assertFalse(c.provider_gate(v,0,self.t))
        r=c.resume(v,self.new,idle,self.t);self.assertTrue(c.provider_gate(r,0,self.t))
        self.assertEqual(c.observe(r,self.new,self.t),r)
        self.assertEqual(r["revision"],5);self.assertEqual(r["previous_event_sha256"],c.sha(v));self.assertEqual(r["idle"],idle)
    def test_non_idle_or_partial_generation_rejected(self):
        d=c.request_pause(self.doc,self.t)
        for k,v in (("reserved",True),("unresolved",1),("held",True),("worker_idle",False),("relay_idle",False),("relay_completed_streams",5),("seen_request_sha256","c"*64)):
            with self.assertRaises(ValueError):c.quiesce(d,dict(self.idle(d),**{k:v}),self.t)
    def test_only_exact_ro_source_changes(self):
        cases=[]
        for k,v in (("image","sha256:"+"f"*64),("config_sha256","f"*64),("host_sha256","1"*64),("source_review_sha256",self.before["source_review_sha256"])):
            cases.append(dict(deepcopy(self.after),**{k:v}))
        for src in ("/root/credentials","/mnt/wokker-db-secure","/mnt/wokker-db-secure/employee-sales-static-v2/iiko-core","/mnt/wokker-db-secure/employee-sales-static-v2/../other"):
            q=deepcopy(self.after);q["mounts"][-1]["source"]=src;cases.append(q)
        q=deepcopy(self.after);q["mounts"][0]["source"]="/mnt/wokker-db-secure/employee-sales-static-v2/other";cases.append(q)
        q=deepcopy(self.after);q["mounts"][-1]["rw"]=True;cases.append(q)
        q=deepcopy(self.after);q["source_files"]={"/tmp/other":"f"*64};cases.append(q)
        for bad in cases:
            with self.assertRaises(ValueError):c.candidate(self.before,bad)
    def test_primary_reader_extra_unknown_or_changed_snapshot_rejected(self):
        d=c.request_pause(self.doc,self.t);idle=self.idle(d);w=c.begin_switch(c.quiesce(d,idle,self.t),self.t)
        for i in (0,1):
            q=deepcopy(self.new);q[i]["inspect_sha256"]="d"*64
            with self.assertRaises(ValueError):c.verify_new(w,q,self.after,idle,self.t)
        extra=deepcopy(self.new);extra.append(dict(self.new[2],name="/other",id="b"*64))
        with self.assertRaises(ValueError):c.observe(w,extra,self.t,self.after)
        with self.assertRaises(ValueError):c.verify_new(w,self.new,self.after,dict(idle,history_sha256="d"*64),self.t)
        with self.assertRaises(ValueError):c.verify_new(w,self.old,self.after,idle,self.t)
    def test_expiry_sticky_hold_no_provider(self):
        d=c.request_pause(self.doc,self.t);self.assertFalse(c.provider_gate(d,0,self.exp));q=c.observe(d,self.old,self.exp)
        self.assertEqual(q["phase"],"HOLD");self.assertFalse(c.provider_gate(q,0,self.exp))
        with self.assertRaises(ValueError):c.request_pause(q,self.exp)
        with self.assertRaises(ValueError):c.resume(q,self.new,self.idle(d),self.exp)
if __name__=="__main__":unittest.main()
