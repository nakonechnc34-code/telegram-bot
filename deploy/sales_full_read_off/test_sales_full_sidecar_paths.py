import re,unittest,ast
from pathlib import Path
from sales_full_sidecar_paths import READS,POSTS,allowed
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
class Sidecar(unittest.TestCase):
    def test_exact_disjoint_proxy_paths(self):
        c=(ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-full-sales-sidecar").read_text()
        m={k:frozenset(v.split()) for k,v in re.findall(r"@(nativeRead|nativePost|fullSalesRead|fullSalesPost) \{\n\s*method [A-Z]+\n\s*path ([^\n]+)",c)}
        self.assertEqual(m["fullSalesRead"],READS);self.assertEqual(m["fullSalesPost"],POSTS)
        self.assertFalse(m["nativeRead"]&READS);self.assertFalse(m["nativePost"]&POSTS)
        self.assertEqual(c.count("reverse_proxy unix//run/wokker-sales-full-web/portal.sock"),1)
        self.assertEqual(c.count("reverse_proxy unix//run/wokker-employee-public/portal.sock"),1)
        self.assertNotIn(("POST","/api/portal/login"),allowed())
        self.assertNotIn(("GET","/"),allowed())
        self.assertNotIn(("POST","/api/wokker/native/v1/sales/overview"),allowed())
        ast.parse((HERE/"public_employee_full_sales_sidecar_runtime.py").read_text())
if __name__=="__main__":unittest.main()
