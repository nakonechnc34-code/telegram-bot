import unittest
from pathlib import Path
import sales_native_realdictrow_hotfix_off as o
HERE=Path(__file__).resolve().parent
class Hotfix(unittest.TestCase):
    def test_exact_source_blobs_and_only_two_mount_replacements(self):
        for n,pin in o.PINS.items():self.assertEqual(o.gitblob((HERE/n).read_bytes()),pin,n)
        old=Path("/fixture/old")
        a=["docker","run","--network","none","--read-only","-v",str(old/"public_employee_full_sales_sidecar_runtime.py")+":/run/public_employee_full_sales_runtime.py:ro","-v",str(o.WORKER/"portal-code")+":/run/sales-full-portal-code:ro","-v",str(o.WORKER/"portal-proof")+":/run/sales-full-portal-proof:ro","-v","/run/wokker-sales-full-reader:/run/wokker-sales-full-reader:ro","--sidecar-http"]
        b=o.new_args(a,old)
        self.assertEqual(len([1 for x,y in zip(a,b) if x!=y]),2)
        self.assertIn(str(o.WORKER/"portal-proof")+":/run/sales-full-portal-proof:ro",b)
        self.assertIn("/run/wokker-sales-full-reader:/run/wokker-sales-full-reader:ro",b)
        self.assertIn("ExecStart=",o.DROP_BODY.decode())
        self.assertNotIn("caddy",o.DROP_BODY.decode().lower())
if __name__=="__main__":unittest.main()
