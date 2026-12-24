from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from utils import vendor_local_preflight as p

class PreflightTests(unittest.TestCase):
    def test_explicit_run_id(self):
        uid="aaaa1111-2222-4333-8444-555555555555"
        self.assertIsNone(p.run_id({}))
        self.assertIsNone(p.run_id({"WOKKER_VENDOR_LOCAL_PREFLIGHT_ENABLED":"1","WOKKER_VENDOR_LOCAL_PREFLIGHT_RUN_ID":"x"}))
        self.assertEqual(p.run_id({"WOKKER_VENDOR_LOCAL_PREFLIGHT_ENABLED":"1","WOKKER_VENDOR_LOCAL_PREFLIGHT_RUN_ID":uid}),uid)
    def test_resource_guard(self):
        self.assertEqual(p.limit_for_browser(2*1024*p.MIB,255*p.MIB),int(2*1024*p.MIB*.70))
        self.assertIsNone(p.limit_for_browser(512*p.MIB,255*p.MIB))
        self.assertIsNone(p.limit_for_browser(1024*p.MIB,600*p.MIB))
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/"memory.max").write_text(str(1024*p.MIB))
            (root/"memory.current").write_text(str(200*p.MIB))
            self.assertEqual(p.read_memory(root),(1024*p.MIB,200*p.MIB))
            (root/"memory.max").write_text("max")
            self.assertIsNone(p.read_memory(root))
    def test_marker_once_no_replay(self):
        with TemporaryDirectory() as d:
            root=Path(d)/"private"
            self.assertTrue(p.mark_once("test",root))
            self.assertFalse(p.mark_once("test",root))
if __name__=="__main__":unittest.main()
