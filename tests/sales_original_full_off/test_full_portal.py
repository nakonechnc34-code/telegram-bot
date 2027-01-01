import sys,unittest,py_compile,tempfile,os
from pathlib import Path
from aiohttp import web
os.environ["DATABASE_URL"]="postgresql://nobody@/fixture?host=/nonexistent-wokker-fixture"
os.environ["ADMIN_PASSWORD"]="fixture-sentinel-unused"
os.environ["ENV"]="development"
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"deploy/closed_portal_owner_off"),str(ROOT/"deploy/sales_full_read_off"),str(ROOT)]
from full_sales_portal_mount import FullSalesPortalMount,READS,POSTS,QUERIES,PREVIEW_PAGE
from native_gateway import NativeMount
from employee_sales_mount import EmployeeSalesMount
class Portal(unittest.TestCase):
    def test_exact_route_assembly_no_duplicate_or_legacy_write(self):
        n=object.__new__(NativeMount);p=object.__new__(EmployeeSalesMount)
        mount=FullSalesPortalMount(n,p);app=web.Application();mount.mount(app)
        got=[(r.method,r.resource.canonical) for r in app.router.routes()]
        self.assertEqual(len(got),len(set(got)))
        self.assertEqual(set(got),{("GET",x) for x in READS if x not in ("/portal-module.css","/portal-module.js")}|{("POST",x) for x in POSTS})
        self.assertIn(("GET",PREVIEW_PAGE),got);self.assertNotIn(("POST","/api/sales/login"),got);self.assertNotIn(("POST","/api/sales/import"),got)
    def test_caddy_explicit_paths_and_runtime_syntax(self):
        c=(ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-full-sales-pilot").read_text()
        lines=[x.strip().split()[1:] for x in c.splitlines() if x.strip().startswith("path /")]
        read=set(lines[0]);post=set(lines[1])
        self.assertTrue(READS<=read and POSTS<=post)
        self.assertIn("/api/wokker/native/v1/workspace",read);self.assertIn("/api/wokker/native/v1/login",post)
        self.assertNotIn("/api/sales/login",post);self.assertNotIn("/api/sales/import",post);self.assertFalse(any("*" in x for x in read|post))
        with tempfile.TemporaryDirectory() as d:
            py_compile.compile(str(ROOT/"deploy/closed_portal_owner_off/public_employee_full_sales_runtime.py"),cfile=str(Path(d)/"runtime.pyc"),doraise=True)
if __name__=="__main__":unittest.main()
