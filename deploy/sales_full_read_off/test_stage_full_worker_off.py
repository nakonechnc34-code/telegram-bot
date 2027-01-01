import unittest
from stage_full_worker_off import runtime_args,UID,GID,CODE,LEGACY,HISTORY_SHA
class WorkerPlan(unittest.TestCase):
    def test_isolated_args(self):
        image="sha256:"+"a"*64
        a=runtime_args(image,"OFF");b=runtime_args(image,"IMMUTABLE_POINTER_V1")
        self.assertIn("--network",a);self.assertEqual(a[a.index("--network")+1],"none")
        self.assertIn("--read-only",a);self.assertEqual(a[a.index("--user")+1],f"{UID}:{GID}")
        self.assertNotIn("-p",a);self.assertNotIn("--publish",a);self.assertEqual(a[-4:],["python",image,"-I","-B","/worker-code/private_reader_runtime.py"][-4:])
        self.assertFalse(any("normalized-reader" in x for x in a))
        self.assertTrue(any(x.endswith(":/sales-core-normalized-reader:ro") for x in b))
        self.assertEqual(len(CODE),4);self.assertEqual(len(LEGACY),11);self.assertRegex(HISTORY_SHA,r'^[a-f0-9]{64}
        with self.assertRaises(RuntimeError):runtime_args("unreviewed-tag","OFF")
if __name__=="__main__":unittest.main()
);self.assertEqual(HISTORY_SHA,'6494733ac15bdf4a2d53b64e2bf592dcad0de8eeab4ad71164ecf94f275c0a2b')
        with self.assertRaises(RuntimeError):runtime_args("unreviewed-tag","OFF")
if __name__=="__main__":unittest.main()
