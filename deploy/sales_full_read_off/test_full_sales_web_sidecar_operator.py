import ast,re,sys,unittest
from pathlib import Path
from types import SimpleNamespace
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
import full_sales_web_sidecar_operator as o
from sales_full_sidecar_paths import READS,POSTS
class PublicSidecar(unittest.TestCase):
    def test_exact_caddy_delta(self):
        old=(ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-android-pilot").read_bytes()
        new=(ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-full-sales-sidecar").read_bytes()
        o.exact_paths(old,new)
        with self.assertRaises(RuntimeError):o.exact_paths(old,new.replace(b"/api/sales/me ",b"/api/sales/login /api/sales/me "))
    def test_source_and_service_limits(self):
        for f in ("full_sales_entry_restart_guard.py","full_sales_web_sidecar_operator.py","public_employee_full_sales_sidecar_runtime.py"):ast.parse((HERE/f).read_text())
        self.assertIn(b"PartOf=wokker-employee-entry.service",o.SIDE_BODY)
        self.assertNotIn(b"ExecStop=",o.WORK_BODY)
        self.assertIn(b"--",o.WORK_BODY.replace(b" -I -B ",b"--"))
        self.assertNotIn(("POST","/api/portal/login"),__import__("sales_full_sidecar_paths").allowed())
if __name__=="__main__":unittest.main()
