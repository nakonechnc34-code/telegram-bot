import unittest
from pathlib import Path
from types import SimpleNamespace
import sales_static_assets_hotfix_off as o
class Exact(unittest.TestCase):
    def test_exact_pins_and_only_two_mount_replacements(self):
        for n,pin in o.PINS.items():self.assertEqual(o.gitblob((Path(__file__).parent/n).read_bytes()),pin,n)
        prior=SimpleNamespace(STATE=Path("/mnt/wokker-db-secure/employee-sales-realdictrow-hotfix-v1"))
        a=["docker","run","--network","none","--read-only","-v",str(prior.STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro","-v",str(prior.STATE/"portal-code")+":/run/sales-full-portal-code:ro","-v","unchanged:/worker:ro","--sidecar-http"]
        b=o.new_args(a,prior)
        self.assertEqual(len([1 for x,y in zip(a,b) if x!=y]),2)
        self.assertIn("91-immutable-static-assets.conf",str(o.DROP))
        self.assertIn("--read-only",b);self.assertEqual(b[b.index("--network")+1],"none")
        self.assertIn("unchanged:/worker:ro",b)
if __name__=="__main__":unittest.main()
