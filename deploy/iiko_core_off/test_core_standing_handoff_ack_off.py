import unittest,tempfile,os
from datetime import datetime,timezone,timedelta
from pathlib import Path
import core_standing_handoff_ack_off as a
class Ack(unittest.TestCase):
    def setUp(self):self.doc=dict(batch=0,result_sha256="a"*64,source_review_sha256="b"*64,normalized_sha256="c"*64,stage_result_sha256="d"*64,publication_allowed=False)
    def test_exact_ack_no_default(self):
        self.assertEqual(a.validate(self.doc,0,"a"*64),self.doc)
        for q in (dict(self.doc,batch=1),dict(self.doc,result_sha256="e"*64),dict(self.doc,publication_allowed=True)):
            with self.assertRaises(ValueError):a.validate(q,0,"a"*64)
        self.assertEqual(a.wait("/fixture",0,"a"*64,datetime.now(timezone.utc)+timedelta(minutes=1),read_ack=lambda *_:self.doc,require_mount=False),self.doc)
        self.assertIsNone(a.wait("/fixture",0,"a"*64,datetime.now(timezone.utc),read_ack=lambda *_:self.doc,require_mount=False))
    @unittest.skipUnless(os.geteuid()==0,"disposable root fixture")
    def test_ack_immutable_root_group_read(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);os.chown(d,0,10011);os.chmod(d,0o750);self.assertIsNone(a.read(d,0,"a"*64));a.write(d,self.doc)
            self.assertEqual(a.read(d,0,"a"*64),self.doc)
            with self.assertRaises(FileExistsError):a.write(d,self.doc)
if __name__=="__main__":unittest.main()
