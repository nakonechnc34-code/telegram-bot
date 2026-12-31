"""Real PG17 durable gate, exact original auth/tree adapter, local TLS relay."""
import json
from datetime import timedelta
import socket
import threading
import time
import unittest
from unittest.mock import patch

import test_qualification as q
query, local_provider, write, VALUES, DEPT, Q = q.query,q.local_provider,q.write,q.VALUES,q.DEPT,q.Q
import identity_only as identity
import private_tls_bridge as bridge
from contract import decode, private, digest


class Identity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        q.Qualification.setUpClass()

    def setUp(self):
        q.Qualification.setUp(self)
        query("UPDATE "+Q+"account SET account_seconds=2,bucket_seconds=600,lease_seconds=60")

    def arm(self, change=None):
        path,pin = q.Qualification.arm(self)
        with open(path,"rb") as f: m=json.load(f)
        common = ("checked_at","expires_at","account","revision")
        def read(k):
            r=m[k]
            with open(r["path"],"rb") as f: return json.load(f)
        cut,auth,provider,gate,consent = [read(k) for k in ("cutover","authority","provider","gate","consent")]
        del cut["all_callers_fenced"], cut["inflight_zero"]
        cut.update(all_known_callers_fenced=True,known_inflight_zero=True,
                   owner_no_known_external_callers=True,unknown_external_callers_not_ruled_out=True,
                   quiet_since=(self.now-timedelta(minutes=61)).isoformat(),max_inflight_seconds=3600)
        del auth["department"]
        auth["identity_scope_verified"]=True
        provider.update(exact_paths=list(identity.PATHS),max_calls=2,quota_policy_verified=True,
                        remaining_capacity_unknown=True,account_seconds=2,bucket_seconds=600,lease_seconds=60)
        sources=dict(cutover=cut,authority=auth,provider=provider,gate=gate)
        if change:
            key,field,value=change
            sources[key][field]=value
        m.update({k:write(self.root/("identity-"+k+".json"),v) for k,v in sources.items()})
        consent.update({k+"_sha":m[k]["sha256"] for k in sources},two_call_residual_risk_accepted=True)
        m["consent"]=write(self.root/"identity-consent.json",consent)
        m["mode"]="single_point_identity_only"
        del m["department"],m["dates"]
        result=write(self.root/"identity-arm.json",m)
        return result["path"],result["sha256"]

    def attempts(self):
        return q.Qualification.attempts(self)

    def test_exact_two_calls_raw_tls_and_replay_denied(self):
        a=identity.load(*self.arm())
        with local_provider(self.cert,self.key) as p, socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
            path=str(self.root/"r.sock")
            listener.bind(path); listener.listen(1)
            result=[]
            def run():
                try: result.append(bridge.run_tls_relay(listener,("127.0.0.1",p.port),time.monotonic()+15,bridge.os.getuid(),2))
                except Exception: result.append("HOLD")
            thread=threading.Thread(target=run,daemon=True)
            thread.start()
            with patch.object(socket,"create_connection",bridge.via_unix(path)):
                pin=identity.qualify(a,dict(VALUES))
                with self.assertRaises(Exception):
                    identity.qualify(a,dict(VALUES))
            thread.join(5)
            self.assertEqual(result,[2])
            self.assertEqual(p.calls,list(identity.PATHS))
            self.assertFalse(p.bad_request)
        raw=(self.state/"identity.json").read_bytes()
        doc=json.loads(raw)
        self.assertEqual(pin,digest(raw))
        self.assertEqual(doc["format"],"IDENTITY_ONLY_NOT_PUBLISHED")
        self.assertEqual(doc["department"],DEPT)
        self.assertFalse(any(v.encode() in raw for v in VALUES.values()))
        self.assertFalse(b"fixture-token" in raw)
        self.assertEqual(self.attempts(),sorted((p,"complete") for p in identity.PATHS))
        self.assertFalse((self.state/"candidate.json").exists())
        with self.assertRaises(Exception):
            identity.IdentityStore(a).preflight()

    def test_wrong_credentials_zero_calls(self):
        a=identity.load(*self.arm())
        with local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            identity.qualify(a,dict(VALUES,apiKey="wrong"))
        self.assertEqual(p.calls,[])
        self.assertEqual(self.attempts(),[])

    def test_wrong_scope_no_stage(self):
        self.card=identity.iiko_sales.RestaurantCard("fixture_a","Other point","A1")
        a=identity.load(*self.arm())
        with local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            identity.qualify(a,dict(VALUES))
        self.assertEqual(p.calls,list(identity.PATHS))
        self.assertFalse((self.state/"identity.json").exists())
        self.assertEqual(len(self.attempts()),2)

    def test_unfenced_zero_calls(self):
        with self.assertRaises(Exception):
            identity.load(*self.arm(("cutover","all_known_callers_fenced",False)))
        self.assertEqual(self.attempts(),[])

    def test_proof_cannot_expand(self):
        with self.assertRaises(Exception):
            identity.load(*self.arm(("provider","max_calls",3)))
        self.assertEqual(self.attempts(),[])

    def test_unknown_or_ambiguous_stable_department(self):
        for children in (
            [{"type":"DEPARTMENT","name":"Fixture Point","code":"A1"}],
            [{"type":"DEPARTMENT","name":"Fixture Point","code":"A1","iikoUid":DEPT}]*2):
            with self.assertRaises(Exception):
                identity.match([{"children":children}],self.card)


if __name__=="__main__":
    unittest.main()
