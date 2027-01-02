import unittest
from pathlib import Path
from management_profile_review import *
class Tests(unittest.TestCase):
    def test_exact_caddy(self):
        p=Path(__file__).parent
        exact_caddy((p/"Caddyfile.old-exact").read_bytes(),(p/"Caddyfile.employee-management").read_bytes())
        with self.assertRaises(RuntimeError):exact_caddy((p/"Caddyfile.old-exact").read_bytes(),(p/"Caddyfile.employee-management").read_bytes()+b"\n")
    def test_mounts(self):
        old=["docker","run","--read-only","--network","none","-v","/old:/run/public_employee_guest_composed_runtime.py:ro","--entrypoint","python","image","/run/public_employee_guest_composed_runtime.py"]
        new=overlay_args(old);self.assertEqual(new.count("-v"),4)
        self.assertIn("/run/public_employee_management_runtime.py",new)
        self.assertIn("/old:/run/public_employee_guest_composed_runtime.py:ro",new)
        with self.assertRaises(RuntimeError):overlay_args(old+["--read-only"])
if __name__=="__main__":unittest.main()
