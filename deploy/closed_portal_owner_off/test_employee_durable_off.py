import json
from datetime import datetime,timezone
import unittest
from pathlib import Path
import public_employee_durable_runtime as runtime
import employee_durable_operator as op
class Durable(unittest.TestCase):
    def record(self):
        return {"format":"WOKKER_EMPLOYEE_PUBLIC_DURABLE_V1","mode":"EXISTING_EMPLOYEE_ENTRY_DURABLE","runtime_uid":19002,"runtime_gid":19002,"proxy_uid":61184,
          "session_secret":"1a"*32,"peer_receipt_sha256":"a"*64,"image_receipt_sha256":"b"*64,"runtime_source_sha256":runtime.sha(Path(runtime.__file__).read_bytes()),
          "guard_source_sha256":runtime.GUARD_SHA,"caddy_config_sha256":runtime.CADDY_SHA,"public_approval_pin":"c"*64,"release_plan_pin":"d"*64,
          "target_db_oid":5,"socket_identity":{},"created_at":datetime.now(timezone.utc).isoformat(),"public_ingress":True,"sales_public":False,"module_writes":False}
    def test_receipt_keeps_exact_secret_no_expiry(self):
        v=self.record();self.assertEqual(runtime.parse(json.dumps(v).encode())["session_secret"],v["session_secret"])
        for k,bad in (("sales_public",True),("module_writes",True),("release_plan_pin","0"*64),("expires_at","2027-01-01T00:00:00Z")):
            q={**v,k:bad}
            with self.assertRaises(RuntimeError):runtime.parse(json.dumps(q).encode())
    def test_unit_only_exact_entry(self):
        self.assertIn(b"PartOf=wokker-maintenance-public.service",op.UNIT_BODY)
        self.assertIn(b"Restart=on-failure",op.UNIT_BODY)
        self.assertIn(b"RequiresMountsFor=/mnt/wokker-db-secure",op.UNIT_BODY)
        self.assertNotIn(b"session_secret",op.UNIT_BODY)
if __name__=="__main__":unittest.main()
