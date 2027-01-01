"""Synthetic exact pre-provider closure proof: history-preserving recovery only."""
import os,tempfile,unittest,hashlib
from pathlib import Path
from uuid import uuid4
import core_combined_sales_persistent_full_composed_host_off as h

@unittest.skipUnless(os.geteuid()==0,"disposable root-only fixture")
class Recovery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.path=self.root/h.TARGET;self.path.mkdir(mode=0o700)
        for n,uid,gid,mode in (("state",h.UID,h.UID,0o700),("standing-control",0,h.UID,0o750),("handoff-ack",0,h.UID,0o750),("handoff-private",0,0,0o700)):
            p=self.path/n;p.mkdir(mode=mode);os.chown(p,uid,gid);p.chmod(mode)
        self.rows=sorted([dict(request=str(uuid4()),digest=h.sha(str(i).encode()),method="/api/reporting/v1/olap/get",state="complete",lane="sales",limited_recorded=False) for i in range(56)],key=lambda x:x["request"])
        self.base=dict(provider_allowed=False,publication_allowed=False,initial_count=56,held_snapshot_sha256="b"*64,prior_rows=self.rows,account=str(uuid4()),revision=str(uuid4()))
        self.pin=h.sha(h.recovery_enc(self.base))
        old=sorted(({k:v for k,v in x.items() if k!="request"} for x in self.rows),key=lambda x:x["digest"])
        self.write("provider-ca.pem",b"fixture-pem",0,0,0o444)
        policy=dict(initial_count=56,prior_rows=self.rows,account=self.base["account"],revision=self.base["revision"],released_snapshot_sha256="c"*64,scope_sha256="d"*64,held_proof_sha256=self.pin,ca_sha256=h.sha(b"fixture-pem"))
        pp=self.write("combined-standing-policy.json",policy,h.UID,h.UID,0o400)
        self.write("intent.json",dict(version=1,action="PERSISTENT_STANDING_NO_REPLAY",review_sha256=self.pin,held38_proof_sha256=self.pin,policy_sha256=pp,before_snapshot_sha256="b"*64,released_snapshot_sha256="c"*64,publication_allowed=False,scope_sha256="d"*64))
        self.write("release-result.json",dict(held=False,snapshot="c"*64,attempts=old))
        self.write("reheld-result.json",dict(held=True,reserved=False,snapshot="b"*64,attempts=old))
        self.write("closed.json",dict(version=1,held=True,ledger_stopped=True,publication_allowed=False,worker_exit=78))
        self.write("worker.log",b"CORE_COMBINED_REFRESH_HOLD_NO_REPLAY\n");self.write("relay.log",b"CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY\n")
        self.write("state/owner.lock",b"",h.UID,h.UID,0o600)
        self.write("standing-control/control.json",dict(format="WOKKER_CORE_STANDING_CONTROL_V1",policy_sha256=pp,state="RUN"),0,h.UID,0o440)
    def write(self,n,value,uid=0,gid=0,mode=0o400):
        f=self.path/n
        if f.exists():f.chmod(0o600)
        b=value if isinstance(value,bytes) else h.recovery_enc(value);f.write_bytes(b);os.chown(f,uid,gid);f.chmod(mode);return h.sha(b)
    def test_exact_no_calls_recovery_and_old_intent_retained(self):
        r=h.recovery_record(self.root,self.path,self.base,self.pin)
        self.assertEqual((r["attempts_total"],r["new_attempts"],r["provider_streams"]),(56,0,0))
        dest=self.root/r["archive_name"];os.rename(self.path,dest);self.path=dest
        doc=dict(self.base,preprovider_recovery=dict(r,recovery_approval_reference="actual-owner-ref"))
        self.assertEqual(h.recovery_base(self.root,doc),self.base)
        self.assertTrue((dest/"intent.json").exists())
        self.write("state/new.intent",{},h.UID,h.UID,0o600)
        with self.assertRaises(ValueError):h.recovery_base(self.root,doc)
    def test_any_stream_or_changed_hold_rejected(self):
        self.write("relay.log",b"CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY\nCORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE 1\n")
        with self.assertRaises(ValueError):h.recovery_record(self.root,self.path,self.base,self.pin)
        self.write("relay.log",b"CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY\n")
        self.write("reheld-result.json",dict(held=True,reserved=False,snapshot="e"*64,attempts=[]))
        with self.assertRaises(ValueError):h.recovery_record(self.root,self.path,self.base,self.pin)
if __name__=="__main__":unittest.main()
