import importlib.util
import json
from pathlib import Path
import unittest
import os
import stat
import tempfile
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
P=Path(__file__).with_name("prepare_combined_owner_sales_receipt.py")
spec=importlib.util.spec_from_file_location("combined",P);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Receipt(unittest.TestCase):
    def sample(self):
        return dict(format="PRIVATE_OWNER_SALES_OVERLAY_BUILD_ONLY_V1",source_revision=m.REV,base_tag=m.BASE_TAG,
          base_config_id="sha256:"+"a"*64,tag=m.TAG,local_config_id="sha256:"+"b"*64,dockerfile_sha256="c"*64,
          source_file_sha256={k:"d"*64 for k in m.PINS},source_blob_pins=m.PINS,containers_unchanged=True,
          public_ingress=False,runtime_started=False,historical_peer_enabled=False,publication_allowed=False,activation="HOLD")
    def test_runtime_directory_modes_under_root_umask(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"out";out.mkdir();path=Path(d)/"socket"
            old=os.umask(0o077)
            try:
                with patch.object(m.os,"chown"):
                    rdir=m.make_runtime_dirs(out,path,19001)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o700)
                self.assertEqual(stat.S_IMODE(rdir.stat().st_mode),0o750)
            finally:os.umask(old)
    def test_exact_overlay(self):
        d=self.sample()
        self.assertEqual(m.combined(json.dumps(d).encode(),d["base_config_id"]),d)
        for k,value in (("runtime_started",True),("publication_allowed",True),("source_revision","x"),("source_blob_pins",{})):
            with self.assertRaises(ValueError):m.combined(json.dumps(d|{k:value}).encode(),d["base_config_id"])
    def test_sales_scope(self):
        now=datetime.now(timezone.utc)
        d=dict(format="WOKKER_OWNER_PRIVATE_SALES_MOUNT_V1",mode="PRIVATE_OWNER_REVENUE_ONLY",owner_uid=1,runtime_uid=19001,runtime_gid=19001,
            preview_path="/mnt/wokker-db-secure/sales-private-preview-v1/preview.json",preview_sha256="a"*64,
            transfer_receipt_sha256="b"*64,runtime_approval_pin="c"*64,checked_at=now.isoformat(),
            expires_at=(now+timedelta(minutes=20)).isoformat(),publication_allowed=False,public_ingress=False,business_writes=False,historical_peer_enabled=False)
        self.assertEqual(m.sales(json.dumps(d).encode(),1,19001,19001,now)[0],d)
        for k,value in (("owner_uid",2),("business_writes",True),("historical_peer_enabled",True),("preview_path","/tmp/preview.json")):
            with self.assertRaises(ValueError):m.sales(json.dumps(d|{k:value}).encode(),1,19001,19001,now)
if __name__=="__main__":unittest.main()
