import unittest
from pathlib import Path
from types import SimpleNamespace
import full_sales_web_shadow_off as m
class Shadow(unittest.TestCase):
    def test_exact_shadow_replaces_only_runtime_socket_name_and_adds_ro(self):
        old=Path("/run/wokker-employee-public/portal.sock")
        op=SimpleNamespace(NAME="wokker-employee-public-browser",HTTP=old)
        args=["docker","run","--name",op.NAME,"--network","none","--read-only","-v",str(old.parent)+":"+str(old.parent)+":rw","-v","/tmp/guest.py:/run/public_employee_guest_held_runtime.py:ro","-v","/tmp/auth:/run/auth:ro","--entrypoint","python","image","-I","-B","/run/public_employee_guest_held_runtime.py"]
        guest=SimpleNamespace(args_guest=lambda *a:list(args))
        x=m.args_shadow(guest,None,None,None,op,{"plan":{}},Path("/protected/source"))
        self.assertIn(m.SHADOW_NAME,x);self.assertNotIn(op.NAME,x)
        self.assertEqual(x[-1],"--shadow-http")
        self.assertEqual([x[i+1] for i,v in enumerate(x) if v=="-v" and x[i+1].endswith(":rw")],[str(m.SHADOW_HTTP.parent)+":"+str(m.SHADOW_HTTP.parent)+":rw"])
        self.assertEqual(sum(v=="-v" for v in x),sum(v=="-v" for v in args)+8)
        self.assertIn("/tmp/auth:/run/auth:ro",x)
        self.assertIn("/run/wokker-sales-full-reader:/run/wokker-sales-full-reader:ro",x)
        self.assertNotIn("--publish",x)
if __name__=="__main__":unittest.main()
