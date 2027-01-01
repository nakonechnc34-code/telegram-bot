"""Offline wrapper sequencing; never runs provider or production."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json,unittest
from unittest.mock import patch
import core_standing_prepare_off as p
class Prepare(unittest.TestCase):
    def setUp(self):
        self.t=datetime(2027,1,1,10,tzinfo=timezone.utc);self.exp=(self.t+timedelta(hours=1)).isoformat()
        self.pin="a"*64;self.paths=["/dev/shm/"+x+".json" for x in ("dir","fence","policy","scope","owner","launch")]
    def test_exact_readonly_sequence(self):
        cfg=dict(local_helper="/lh",vault="/fixture-vault",port="55432",oid="5",system="fixture")
        scope=dict(expires_at=(self.t+timedelta(minutes=8)).isoformat())
        calls=[];written=[]
        def source(path,*_):
            if str(path)=="/cfg":return json.dumps(cfg).encode()
            if str(path)==self.paths[3]:return json.dumps(scope).encode()
            return b"fixture"
        def run(stage,argv,pattern):
            calls.append((stage,[str(x) for x in argv]))
            if stage=="DIRECTORY_READ_ONLY":return ["CORE_LOCAL_ACTIVE_DIRECTORY_CARDS_READ_ONLY","14","14","0",self.pin]
            if stage=="OWNER_POLICY_RECEIPTS":return ["CORE_NETWORK_OWNER_POLICY_RECEIPTS_PREPARED_OFF",self.pin,self.pin]
            if stage=="FRESH_SCOPE":return ["CORE_NETWORK_SCOPE_READY_OFF_NO_DATABASE_NO_PROVIDER",self.pin]
            if stage=="HOST_CHECK":return ["CORE_STANDING_HOST_CHAIN_SCOPE_OWNER_READY_OFF_NO_DATABASE"]
            self.fail(stage)
        def put(path,d):written.append((path,d));return self.pin
        with patch.object(p,"now",return_value=self.t),patch.object(p,"source",side_effect=source),patch.object(p,"new",side_effect=self.paths),\
             patch.object(p,"run",side_effect=run),patch.object(p,"empty_docker") as docker,patch.object(p,"put",side_effect=put),\
             patch.object(p.os,"geteuid",return_value=0),patch.object(Path,"read_text",return_value="header\n"):
            p.prepare("/scope","/review","/op","/refresh","/directory","/old","/ac","/cfg",self.pin,"/src","b"*32,self.pin,self.pin,self.pin,
                      self.t.isoformat(),self.exp,"owner-ref",self.pin,"-","-")
        self.assertEqual([x[0] for x in calls],["DIRECTORY_READ_ONLY","OWNER_POLICY_RECEIPTS","FRESH_SCOPE","HOST_CHECK"])
        self.assertEqual(docker.call_count,2);self.assertEqual(written[0][1]["max_batches"],12)
        receipt=written[-1][1];self.assertEqual(receipt["action"],"CORE_STANDING_HOST_CHECK_ONLY_NO_PROVIDER")
        self.assertEqual(len(receipt["execute_argv"]),18);self.assertEqual(receipt["execute_argv"][4],"--execute")
        self.assertTrue(all("--execute" not in argv for _,argv in calls))
    def test_coexist_rechecks_exact_host_no_execute(self):
        d=dict(version=1,action="CORE_STANDING_HOST_CHECK_ONLY_NO_PROVIDER",scope_expires_at=(self.t+timedelta(minutes=8)).isoformat(),owner_expires_at=self.exp,
            execute_argv=p.PY+["/host","--execute"]+["fixture"]*13)
        seen=[];written=[]
        def run(stage,argv,pattern):seen.append((stage,argv));return ["CORE_STANDING_HOST_CHAIN_SCOPE_OWNER_READY_OFF_NO_DATABASE"]
        with patch.object(p,"now",return_value=self.t),patch.object(p,"launch_record",return_value=d),patch.object(p,"source"),patch.object(p,"run",side_effect=run),patch.object(p,"new",return_value="/dev/shm/new.json"),patch.object(p,"put",side_effect=lambda path,doc:written.append(doc) or self.pin):
            p.coexist_check("/dev/shm/old.json",self.pin,"/dev/shm/portal.json",self.pin)
        self.assertEqual(seen[0][0],"COEXIST_HOST_CHECK");self.assertEqual(seen[0][1][4],"--check")
        self.assertEqual(written[0]["execute_argv"][4],"--execute");self.assertEqual(len(written[0]["execute_argv"]),20)
        self.assertEqual(written[0]["execute_argv"][-2:],["/dev/shm/portal.json",self.pin])
    def test_attestation_stays_original_but_review_fresh(self):
        old=(self.t-timedelta(minutes=11)).isoformat()
        a,e=p.window(old,self.exp,"fixture",12,self.t,attestation=True)
        self.assertEqual(a.isoformat(),old);self.assertEqual(e.isoformat(),self.exp)
        self.assertEqual(p.owner(self.t.isoformat(),self.exp,"fixture",self.pin,self.pin,12,self.t)["checked_at"],self.t.isoformat())
        with self.assertRaises(ValueError):p.window((self.t-timedelta(minutes=61)).isoformat(),self.exp,"fixture",12,self.t,attestation=True)
        with self.assertRaises(ValueError):p.window(old,(self.t+timedelta(hours=2)).isoformat(),"fixture",12,self.t,attestation=True)
    def test_pin_diagnostic_is_categorical_only(self):
        import io,contextlib
        def source(path,*_):
            if str(path).endswith("core_network_revenue_release.py"):raise ValueError("SHA256")
            return b"fixture"
        out=io.StringIO()
        with patch.object(p.os,"geteuid",return_value=0),patch.object(Path,"read_text",return_value="header\n"),patch.object(p,"source",side_effect=source),contextlib.redirect_stdout(out):
            with self.assertRaises(ValueError):p.qualify_pins("/scope","/review","/op","/refresh","/directory","/old","/ac","/cfg",self.pin,"/src","b"*32,self.pin,self.pin,self.pin,self.t.isoformat(),self.exp,"owner-ref",self.pin,"-","-")
        self.assertEqual(out.getvalue(),"CORE_STANDING_PINS_HOLD_LABEL=NETWORK REASON=SHA256\n")
    def test_exact_known_stage_prefix_only(self):
        from types import SimpleNamespace
        marker="IDENTITY_OPERATOR_FOUR_SOURCES_PINNED_OFF"
        good="CORE_NETWORK_SCOPE_READY_OFF_NO_DATABASE_NO_PROVIDER "+self.pin
        pattern=r"CORE_NETWORK_SCOPE_READY_OFF_NO_DATABASE_NO_PROVIDER [a-f0-9]{64}"
        for stage,lines,rc,ok in (("FRESH_SCOPE",[marker,good],0,True),("FRESH_SCOPE",[good],0,True),
                ("FRESH_SCOPE",["unexpected",good],0,False),("FRESH_SCOPE",[marker,marker,good],0,False),
                ("FRESH_SCOPE",[marker,good],78,False),("DIRECTORY_READ_ONLY",[marker,good],0,False)):
            with patch.object(p.subprocess,"run",return_value=SimpleNamespace(returncode=rc,stdout=("\n".join(lines)+"\n").encode())):
                if ok:self.assertEqual(p.run(stage,["fixture"],pattern)[-1],self.pin)
                else:
                    with self.assertRaises(ValueError):p.run(stage,["fixture"],pattern)
        final="CORE_STANDING_HOST_CHAIN_SCOPE_OWNER_READY_OFF_NO_DATABASE"
        for stage in ("HOST_CHECK","COEXIST_HOST_CHECK"):
            with patch.object(p.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout=(marker+"\n"+final+"\n").encode())):
                self.assertEqual(p.run(stage,["fixture"],final),[final])
    def test_owner_expiry_and_stale_rejected(self):
        self.assertTrue(p.owner(self.t.isoformat(),self.exp,"fixture",self.pin,self.pin,12,self.t)["no_publication"])
        for checked,expiry,ref,batches in ((self.t.isoformat(),(self.t+timedelta(hours=3)).isoformat(),"fixture",12),
                ((self.t-timedelta(minutes=11)).isoformat(),self.exp,"fixture",12),(self.t.isoformat(),self.exp,"",12),
                (self.t.isoformat(),self.exp,"fixture",13)):
            with self.assertRaises(ValueError):p.owner(checked,expiry,ref,self.pin,self.pin,batches,self.t)
if __name__=="__main__":unittest.main()
