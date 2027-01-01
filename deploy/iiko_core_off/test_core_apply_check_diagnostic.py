"""Exact diagnostic wrapper cannot invoke mutation, emits fixed metadata only."""
import contextlib,io,unittest
from unittest.mock import patch
import core_apply_check_diagnostic as d
class Cases(unittest.TestCase):
    def args(self,mode):return ["/public/apply.py",mode,"/public/review.py","/public/operator.py","/public/refresh.py","/private/cfg","cfgpin","/private/src","luks","/private/review","reviewpin","/private/fence","fencepin"]
    def test_apply_never_invoked(self):
        with patch.object(d,"module") as mod,contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(d.diagnose(self.args("--apply")),78);mod.assert_not_called()
    def test_failure_does_not_print_exception_text(self):
        with patch.object(d,"module") as mod,contextlib.redirect_stdout(io.StringIO()) as out:
            mod.return_value.execute.side_effect=ValueError("private synthetic secret")
            self.assertEqual(d.diagnose(self.args("--check")),78)
            self.assertNotIn("private synthetic secret",out.getvalue())
            self.assertIn("CORE_APPLY_CHECK_DIAG_HOLD_STAGE=EXACT_OFF_CHECK",out.getvalue())
            mod.return_value.execute.assert_called_once_with(*self.args("--check")[1:])
