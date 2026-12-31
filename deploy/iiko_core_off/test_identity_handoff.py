"""Exact real local TLS identity stage + actual PG17 peer ledger handoff."""
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import unittest

import test_identity_only as t
import identity_handoff as handoff
import identity_only as identity
from contract import digest, UnixStore


class Handoff(t.Identity):
    def test_handoff_preserves_exact_two_attempts_and_cooldown(self):
        arm=identity.load(*self.arm())
        with t.local_provider(self.cert,self.key) as p:
            sha=identity.qualify(arm,dict(t.VALUES))
            self.assertEqual(p.calls,list(identity.PATHS))
            snapshot=lambda: [t.query("SELECT * FROM "+t.Q+n+" ORDER BY 1,2")
                               for n in ("account","method","attempt")]
            before=snapshot()
            outdir=self.root/"handoff";outdir.mkdir(mode=0o700)
            now=datetime.now(timezone.utc)
            common=dict(account=self.account,revision=self.revision,checked_at=now.isoformat(),
                        expires_at=(now+timedelta(minutes=4)).isoformat())
            meta=(arm.socket_dir/f".s.PGSQL.{arm.port}").lstat()
            gate=dict(common,database=handoff.DB,database_oid=arm.db_oid,socket_dir=str(arm.socket_dir),
                      port=arm.port,device=meta.st_dev,inode=meta.st_ino,owner_uid=meta.st_uid,
                      dedicated_cluster=True,peer_only=True,no_tcp=True,same_durable_storage_verified=True,
                      evidence_sha256="a"*64)
            custody=dict(common,original_arm_sha256=arm.pin,identity_sha256=sha,
                         original_final_marker_verified=True,durable_run_custody_verified=True,
                         evidence_sha256="b"*64)
            m=dict(version=1,mode="identity_handoff_readonly",expires_at=common["expires_at"],
                   old_arm=dict(path=str(arm.path),sha256=arm.pin),
                   identity=dict(path=str(self.state/"identity.json"),sha256=sha),
                   gate=t.write(self.root/"handoff-gate.json",gate),
                   custody=t.write(self.root/"handoff-review.json",custody),output_dir=str(outdir))
            order=t.write(self.root/"handoff-order.json",m)
            review=handoff.load(order["path"],order["sha256"])
            captured=handoff.capture(review)
            raw=(outdir/"custody.json").read_bytes()
            r=json.loads(raw)
            self.assertEqual(captured,digest(raw))
            self.assertEqual(r["format"],"IDENTITY_CUSTODY_ONLY_QUALIFICATION_HOLD")
            self.assertEqual(r["reason"],"EXACT_977_PACING_INCOMPATIBLE")
            self.assertEqual(r["identity_sha256"],sha)
            self.assertEqual(len(r["attempts"]),2)
            self.assertEqual(set(r["method_not_before"]),{"auth","dictionary","metadata","olap"})
            self.assertFalse(any(v.encode() in raw for v in t.VALUES.values()))
            self.assertEqual(snapshot(),before)
            with self.assertRaises(Exception):handoff.capture(review)
            with self.assertRaises(Exception):handoff.load(order["path"],"0"*64)
            self.assertEqual(snapshot(),before)
            self.assertFalse((self.state/"candidate.json").exists())
            # Original #977 cannot run on the nonempty ledger.
            with self.assertRaises(Exception):UnixStore(arm).preflight()
            # Synthetic-only tamper: even with a new empty output location,
            # history corruption is refused and never repaired.
            out2=self.root/"handoff2";out2.mkdir(mode=0o700)
            m["output_dir"]=str(out2)
            order2=t.write(self.root/"handoff-order2.json",m)
            rev2=handoff.load(order2["path"],order2["sha256"])
            t.query("UPDATE "+t.Q+"attempt SET state='uncertain' WHERE method=%s",(identity.AUTH,))
            damaged=snapshot()
            with self.assertRaises(Exception):handoff.capture(rev2)
            self.assertEqual(snapshot(),damaged)
            self.assertFalse((out2/"custody.json").exists())
            self.assertEqual(p.calls,list(identity.PATHS))


if __name__=="__main__":
    unittest.main()
