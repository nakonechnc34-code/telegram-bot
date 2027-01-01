"""Offline exact scope trace stops before first write."""
from pathlib import Path
import contextlib,hashlib,io,tempfile,unittest
from unittest.mock import patch
import core_scope_diagnostic_off as d
class Diagnostic(unittest.TestCase):
    def fixture(self,fail=False):
        root=tempfile.TemporaryDirectory();self.addCleanup(root.cleanup)
        p=Path(root.name)/"scope.py"
        prefix=["# synthetic no provider"]*188
        prefix+=["def prepare(*args):","    h.put(fenceout, b'forbidden')" ]
        if fail:prefix[187]="def prepare(*args):";prefix[188]="    raise ValueError('PRIVATE_VALUE')"
        p.write_text("\n".join(prefix)+"\n")
        return p,hashlib.sha256(p.read_bytes()).hexdigest()
    def test_before_write(self):
        p,h=self.fixture();out=io.StringIO()
        with patch.object(d,"EXPECTED",h),contextlib.redirect_stdout(out):
            self.assertEqual(d.inspect(str(p),["fixture"]*18),0)
        self.assertIn("STOPPED_BEFORE_WRITE",out.getvalue())
    def test_failure_is_categorical_only(self):
        p,h=self.fixture(True);out=io.StringIO()
        with patch.object(d,"EXPECTED",h),contextlib.redirect_stdout(out):
            self.assertEqual(d.inspect(str(p),["fixture"]*18),78)
        self.assertIn("HOLD_TYPE=ValueError",out.getvalue());self.assertNotIn("PRIVATE_VALUE",out.getvalue())
if __name__=="__main__":unittest.main()
