"""Actual PG17, native TLS via private Unix relay, synthetic credential bundle.
Host read-only SQL verifies prior/final canonical hashes against #992 store.
"""
from pathlib import Path
import json
import os
import socket
import subprocess as sp
import threading
import time
import unittest

import test_identity_continuation_fixture as fixture
from test_qualification import query,Q,VALUES,SOCKET,PORT,DB,write
from contract import digest
import identity_continuation_fixture as cont
import identity_phase_diagnostics as phase
import private_tls_bridge as bridge
import vault_continuation_client as worker
import vault_continuation_operator as operator
import diagnose_identity_ledger as diag

def stack(*args,inp=None,timeout=20):
    assert args[:3]==("exec","-T","ledger")
    cmd=["psql","-XAtq","-v","ON_ERROR_STOP=1","-h",SOCKET,"-p",str(PORT),"-U","postgres","-d",DB,"-v",args[-1]]
    p=sp.run(cmd,input=inp,stdout=sp.PIPE,stderr=sp.PIPE,timeout=timeout)
    if p.returncode:raise AssertionError("fixture read-only psql error: "+p.stderr.decode())
    return p.stdout

class Cases(unittest.TestCase):
    setUpClass=classmethod(fixture.Cases.setUpClass.__func__)
    setUp=fixture.Cases.setUp
    envelope=fixture.Cases.envelope
    assert_prior=fixture.Cases.assert_prior
    def load(self,override=None):
        p,h=self.envelope()
        a=cont.load(p,h)
        self.old=json.loads(Path(a.base.path).read_bytes())
        self.safe=json.loads((self.root/"prior-safe-diagnostic.json").read_bytes())
        self.fpfields=dict(credential_fingerprint=a.fingerprint,company_fingerprint=a.company_fingerprint,binding_sha256=a.binding_pin)
        self.arm=a
        use=dict(checked_at=self.now.isoformat(),expires_at=self.expiry.isoformat(),account=self.account,revision=self.revision,
             continuation_sha256=a.pin,storage_receipt_sha256="7"*64,owner_approved_stored_values_once=True,no_retry=True,no_new_grant=True,no_reset=True)
        if override:use.update(override)
        ref=write(self.root/"stored-use.json",use)
        stored=worker.StoredArm(a,ref["path"],ref["sha256"])
        path=self.root/"credentials.json"
        path.write_text(json.dumps(dict(binding="a"*64,credentials=VALUES),sort_keys=True,separators=(",",":")))
        path.chmod(0o400)
        self.bundle=path;return stored
    def run_tls(self,arm,mode,expected=None):
        with fixture.local_provider(self.cert,self.key,mode) as (calls,port):
            s=self.root/"fixture-relay.sock"
            listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);listener.bind(str(s));listener.listen(2)
            errors=[];completed=[]
            def run():
                try:completed.append(bridge.run_tls_relay(listener,("127.0.0.1",port),time.monotonic()+15,os.getuid(),1 if expected else 2))
                except BaseException as ex:errors.append(str(type(ex)))
            t=threading.Thread(target=run,daemon=True);t.start()
            try:
                values=worker.read_bundle(self.bundle,arm,require_mount=False)
                if expected:
                    with self.assertRaises(phase.PhaseHold) as err:
                        worker.run_scoped(arm,values,bridge.via_unix(str(s)))
                    self.assertIn(expected,err.exception.markers)
                    self.assertNotIn("fixture-private-body",str(err.exception))
                    result=None
                else:
                    result,marks=worker.run_scoped(arm,values,bridge.via_unix(str(s)))
                    self.assertIn("IDENTITY_STAGE_COMPLETE_NOT_PUBLISHED",marks)
                values.clear()
                t.join(8)
                self.assertFalse(t.is_alive())
                if expected:
                    # A classified HTTP error may close TLS abruptly. The
                    # production relay retains HOLD and never opens TREE.
                    self.assertTrue((not errors and completed==[1]) or (errors in (["<class 'ConnectionResetError'>"],["<class 'BrokenPipeError'>"]) and completed==[]))
                else:
                    self.assertFalse(errors);self.assertEqual(completed,[2])
                return result,calls
            finally:listener.close();s.unlink()
    def test_exact_vault_relay_two_new_and_root_final_snapshot(self):
        arm=self.load()
        q=operator.snapshot(diag,stack,arm.db_oid,self.old,self.fpfields,self.safe)
        self.assertEqual(q["prior"],arm.prior_digest);self.assertEqual(q["snapshot"],arm.snapshot_digest)
        result,calls=self.run_tls(arm,"ok")
        self.assertEqual([x for x,t in calls],[cont.AUTH,cont.TREE])
        self.assertGreaterEqual(calls[1][1]-calls[0][1],1.7)
        data=(self.state/"identity-continuation.json").read_bytes()
        final=json.loads(data)
        self.assertEqual(result,digest(data))
        operator.final_snapshot(stack,arm.db_oid,self.old,self.fpfields,q["prior"],final["final_ledger_sha256"])
        self.assert_prior(3)
        with self.assertRaises(ValueError):operator.snapshot(diag,stack,arm.db_oid,self.old,self.fpfields,self.safe)
        print("VAULT_RELAY_TWO_NEW_PRIOR_IMMUTABLE_ROOT_FINAL_HASH_OK",flush=True)
    def test_http400_preserves_prior_and_phase(self):
        a=self.load()
        _,calls=self.run_tls(a,"http400","AUTH_HTTP_400")
        self.assertEqual([x for x,t in calls],[cont.AUTH])
        self.assert_prior(2)
        print("VAULT_HTTP400_COMPLETE_NO_TREE_PRIOR_UNCHANGED_OK",flush=True)
    def test_bad_stored_use_and_bundle_no_permit(self):
        a=self.load({"owner_approved_stored_values_once":False})
        with self.assertRaises(ValueError):a.current()
        self.bundle.chmod(0o600)
        with self.assertRaises(ValueError):worker.read_bundle(self.bundle,a,require_mount=False)
        self.bundle.write_text(json.dumps(dict(binding="b"*64,credentials=VALUES)));self.bundle.chmod(0o400)
        with self.assertRaises(ValueError):worker.read_bundle(self.bundle,a,require_mount=False)
        self.assert_prior(1)
    def test_cooldown_or_stale_diagnostic_or_wrong_grant_rejected(self):
        query("UPDATE "+Q+"method SET not_before=clock_timestamp()+interval '10 minutes' WHERE bucket='auth'")
        a=self.load()
        with self.assertRaises(ValueError):operator.snapshot(diag,stack,a.db_oid,self.old,self.fpfields,self.safe)
        bad=dict(self.safe,attempt_count=2)
        with self.assertRaises(ValueError):operator.snapshot(diag,stack,a.db_oid,self.old,self.fpfields,bad)
        self.assert_prior(1)
        print("VAULT_PRIOR_DIAGNOSTIC_AND_ACTUAL_COOLDOWN_HOLD_OK",flush=True)
