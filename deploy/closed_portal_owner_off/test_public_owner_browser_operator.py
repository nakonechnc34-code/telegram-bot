import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import public_owner_browser_operator as m

class Operator(unittest.TestCase):
    def test_exact_atomic_replace_and_refuse_drift(self):
        with tempfile.TemporaryDirectory() as d:
            q=Path(d)/"Caddyfile";q.write_bytes(b"old");q.chmod(0o644)
            with patch.object(m,"STATIC",q):
                old,meta=m.config()
                m.replace_config(old,b"new",meta)
                self.assertEqual(q.read_bytes(),b"new")
                self.assertEqual(q.stat().st_mode&0o777,0o644)
                with self.assertRaises(RuntimeError):m.replace_config(old,b"unexpected",meta)
                self.assertEqual(q.read_bytes(),b"new")
                m.replace_config(b"new",old,meta)
                self.assertEqual(q.read_bytes(),b"old")
    def test_rollback_attempts_all_even_if_stop_fails(self):
        with patch.object(m,"stop_exact",side_effect=RuntimeError),patch.object(m,"restore") as restore,patch.object(m,"revoke") as revoke,patch.object(m,"cleanup_public_dir") as cleanup:
            self.assertFalse(m.rollback("p",{"owner_uid":1},b"old","meta","image","binsha"))
            restore.assert_called_once_with(b"old","meta","binsha")
            revoke.assert_called_once_with("p",1)
            cleanup.assert_called_once()
if __name__=="__main__":unittest.main()
