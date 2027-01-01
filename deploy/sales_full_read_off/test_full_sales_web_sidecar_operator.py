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
    def test_exact_emergency_or_full_v2_composed_primary_profile(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import full_sales_entry_restart_guard as g
        old=["docker","run","-v","/old:/run/public_employee_guest_held_runtime.py:ro","--entrypoint","python","image","-I","-B","/run/public_employee_guest_held_runtime.py"]
        guest=SimpleNamespace(args_guest=lambda *a:list(old));r={"plan":{}}
        new=g.primary_args(guest,None,None,None,None,r,True)
        emergency=list(new);i=emergency.index(str(g.STATE/g.PRIMARY_RUNTIME)+":/run/"+g.PRIMARY_RUNTIME+":ro")
        emergency[i]="/mnt/wokker-db-secure/employee-primary-composed-emergency-v1/"+g.PRIMARY_RUNTIME+":/run/"+g.PRIMARY_RUNTIME+":ro"
        def inspect(args):
            return {"Config":{"Cmd":args[args.index("--entrypoint")+3:]},"Mounts":[{"Type":"bind","Source":x[0],"Destination":x[1],"RW":x[2]=="rw"} for x in [a.rsplit(":",2) for i,a in enumerate(args) if i and args[i-1]=="-v"]]}
        self.assertEqual(sum(v=="-v" for v in emergency),sum(v=="-v" for v in old)+1)
        self.assertEqual(sum(v=="-v" for v in new),sum(v=="-v" for v in old)+1)
        with patch.object(g,"emergency",return_value=SimpleNamespace(primary_args=lambda *a:emergency)):
            self.assertEqual(g.exact_primary_args(inspect(emergency),guest,None,None,None,None,r),emergency)
            self.assertEqual(g.exact_primary_args(inspect(new),guest,None,None,None,None,r),new)
            with self.assertRaises(RuntimeError):g.exact_primary_args(inspect(old),guest,None,None,None,None,r)
            bad=inspect(new);bad["Mounts"].append({"Type":"bind","Source":"/bad","Destination":"/bad","RW":False})
            with self.assertRaises(RuntimeError):g.exact_primary_args(bad,guest,None,None,None,None,r)
    def test_controlled_restart_and_rollback_order_contract(self):
        import inspect
        source=inspect.getsource(o.activate)
        self.assertIn("android.switch_caddy(op,st,old_caddy,new)",source)
        self.assertIn("primary_id=guard.base_profile",source)
        self.assertIn("worker_id==plan",source)
        self.assertIn("FULL_SALES_SIDECAR_ACTIVATION_FAILED",source)
        rollback=inspect.getsource(o.rollback)
        self.assertLess(rollback.index("op.replace_config"),rollback.index('["systemctl","stop",b.SERVICE]'))
        self.assertLess(rollback.index('["systemctl","stop",b.SERVICE]'),rollback.index("ui.replace_drop"))
        self.assertLess(rollback.index("ui.replace_drop"),rollback.index('["systemctl","restart",op.SERVICE]'))
        self.assertIn("worker_id==",rollback)
    def test_source_and_service_limits(self):
        for f in ("full_sales_entry_restart_guard.py","full_sales_web_sidecar_operator.py","public_employee_full_sales_sidecar_runtime.py"):ast.parse((HERE/f).read_text())
        self.assertIn(b"PartOf=wokker-employee-entry.service",o.SIDE_BODY)
        self.assertNotIn(b"ExecStop=",o.WORK_BODY)
        self.assertNotIn(("POST","/api/portal/login"),__import__("sales_full_sidecar_paths").allowed())
if __name__=="__main__":unittest.main()
