import unittest,ast
from pathlib import Path
from types import SimpleNamespace
import emergency_primary_restart_guard as g
import emergency_primary_recovery_off as o
HERE=Path(__file__).resolve().parent
class Recovery(unittest.TestCase):
    def test_exact_source_and_runtime_args(self):
        for n,pin in o.PINS.items():self.assertEqual(o.gitblob((HERE/n).read_bytes()),pin,n)
        old=["docker","run","-v","/old:/run/public_employee_guest_held_runtime.py:ro","--entrypoint","python","image","-I","-B","/run/public_employee_guest_held_runtime.py"]
        guest=SimpleNamespace(args_guest=lambda *a:list(old));r={"plan":{}}
        new=g.primary_args(guest,None,None,None,None,r,True)
        self.assertIn(str(g.STATE/g.PRIMARY_RUNTIME)+":/run/"+g.PRIMARY_RUNTIME+":ro",new)
        self.assertEqual(new[-1],"/run/"+g.PRIMARY_RUNTIME)
        self.assertEqual(g.primary_args(guest,None,None,None,None,r,False),old)
        self.assertEqual(g.exact_primary_args({"Config":{"Cmd":new[new.index("--entrypoint")+3:]}},guest,None,None,None,None,r),new)
        with self.assertRaises(RuntimeError):g.exact_primary_args({"Config":{"Cmd":["bad"]}},guest,None,None,None,None,r)
        runtime=(HERE/g.PRIMARY_RUNTIME).read_text();ast.parse(runtime);self.assertIn("original_guest.parse_guest",runtime);self.assertNotIn("entry.verify_socket(auth)",runtime)
        self.assertIn(b"employee-primary-composed-emergency-v1",g.DROP_BODY)
if __name__=="__main__":unittest.main()
