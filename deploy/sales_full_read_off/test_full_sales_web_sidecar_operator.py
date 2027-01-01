import ast,re,sys,unittest
from pathlib import Path
from types import SimpleNamespace
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
import full_sales_web_sidecar_operator as o
from sales_full_sidecar_paths import READS,POSTS
class PublicSidecar(unittest.TestCase):
    def test_exact_caddy_delta(self):
        old=(HERE/"fixture-Caddyfile.employee-android-pilot").read_bytes()
        new=(ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-full-sales-sidecar").read_bytes()
        o.exact_paths(old,new)
        with self.assertRaises(RuntimeError):o.exact_paths(old,new.replace(b"/api/sales/me ",b"/api/sales/login /api/sales/me "))
    def test_exact_actual_blob_manifest(self):
        import full_sales_web_shadow_off as shadow
        paths={"Caddyfile.employee-full-sales-sidecar":ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-full-sales-sidecar","Caddyfile.employee-full-sales-pilot":ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-full-sales-pilot","public_employee_full_sales_runtime.py":ROOT/"deploy/closed_portal_owner_off/public_employee_full_sales_runtime.py","sales_original_frontend.py":ROOT/"deploy/closed_portal_owner_off/sales_original_frontend.py","sales_original_readonly_guard.js":ROOT/"deploy/closed_portal_owner_off/sales_original_readonly_guard.js"}
        for n,pin in {**o.PINS,**shadow.SOURCES,**shadow.HELPERS}.items():
            f=paths.get(n,HERE/n)
            self.assertEqual(o.gitblob(f.read_bytes()),pin,n)
    def test_exact_primary_current_or_composed_future_profile(self):
        from types import SimpleNamespace
        import full_sales_entry_restart_guard as g
        old=["docker","run","-v","/old:/run/public_employee_guest_held_runtime.py:ro","--entrypoint","python","image","-I","-B","/run/public_employee_guest_held_runtime.py"]
        guest=SimpleNamespace(args_guest=lambda *a:list(old));r={"plan":{}}
        a=g.primary_args(guest,None,None,None,None,r,False);b=g.primary_args(guest,None,None,None,None,r,True)
        self.assertEqual(a,old);self.assertEqual(sum(v=="-v" for v in b),sum(v=="-v" for v in a)+1)
        self.assertIn(str(g.STATE/g.PRIMARY_RUNTIME)+":/run/"+g.PRIMARY_RUNTIME+":ro",b)
        self.assertEqual(g.exact_primary_args({"Config":{"Cmd":a[a.index("--entrypoint")+3:]}},guest,None,None,None,None,r),a)
        self.assertEqual(g.exact_primary_args({"Config":{"Cmd":b[b.index("--entrypoint")+3:]}},guest,None,None,None,None,r),b)
        with self.assertRaises(RuntimeError):g.exact_primary_args({"Config":{"Cmd":["-I","-B","/other"]}},guest,None,None,None,None,r)
    def test_source_and_service_limits(self):
        for f in ("full_sales_entry_restart_guard.py","full_sales_web_sidecar_operator.py","public_employee_full_sales_sidecar_runtime.py"):ast.parse((HERE/f).read_text())
        self.assertIn(b"PartOf=wokker-employee-entry.service",o.SIDE_BODY)
        self.assertNotIn(b"ExecStop=",o.WORK_BODY)
        self.assertNotIn(("POST","/api/portal/login"),__import__("sales_full_sidecar_paths").allowed())
if __name__=="__main__":unittest.main()
