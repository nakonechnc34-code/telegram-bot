from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch,AsyncMock
import sys
import os
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from zoneinfo import ZoneInfo
from utils.portal_policy import Role
import employee_sales_scope as scope
import employee_sales_mount as m
from sales_private_mount import BoundPreview
def fixture():
    now=datetime.now(timezone.utc)-timedelta(hours=1)
    today=now.astimezone(ZoneInfo("Europe/Moscow")).date()
    return dict(observed_at=now.isoformat(),names={"a":"Alpha","b":"Beta"},
      days=[dict(day=(today-timedelta(days=1)).isoformat(),points=[dict(key="a",coverage="UNKNOWN_NO_ROWS",turnover=None),dict(key="b",coverage="PRESENT",turnover="20.00")]),
            dict(day=today.isoformat(),points=[dict(key="a",coverage="PRESENT",turnover="10.00"),dict(key="b",coverage="PRESENT",turnover="20.00")])])
class Route(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.rows=[dict(key="a",name="A",active=True,territory_manager_id=1),dict(key="b",name="B",active=True,territory_manager_id=2),
          dict(key="closed",name="C",active=False,territory_manager_id=1),dict(key="office",name="Офис",active=True,territory_manager_id=1)]
        self.user=dict(user_id=1,is_super_admin=False,is_blocked=False,is_fired=False,permissions={"sales_access":True},position="TU")
        self.mobile=True;self.doc=fixture()
        roles={"TU":Role.TERRITORY,"HR":Role.HR,"EMPLOYEE":Role.EMPLOYEE,"GUEST":Role.GUEST}
        self.session=SimpleNamespace(get_portal_session_user=AsyncMock(side_effect=lambda req:self.user),_staff_account=lambda u:bool(u),is_mobile_portal_session=lambda req:self.mobile)
        self.modules=patch.dict(sys.modules,{"routes":SimpleNamespace(portal_session=self.session,portal_sales=SimpleNamespace(sales_allowed=lambda u:True)),
          "routes.portal_access":SimpleNamespace(role_for=lambda title,owner:Role.OWNER if owner else roles.get(title,Role.OTHER)),
          "utils.sales_directory":SimpleNamespace(is_sales_office=lambda name,key:key=="office" or name=="Офис")})
        self.modules.start()
        p=object.__new__(BoundPreview);p.read=lambda:self.doc
        self.read=AsyncMock(side_effect=lambda:self.rows)
        self.mount=m.EmployeeSalesMount(p,scope.EmployeeSalesScope(self.read))
        app=web.Application();self.mount.mount(app);self.client=TestClient(TestServer(app));await self.client.start_server()
    async def asyncTearDown(self):
        await self.client.close();self.modules.stop()
    async def test_native_scope_and_existing_tile_form(self):
        self.assertEqual(await self.mount.workspace(self.user,"/sales",False),"/sales")
        self.assertEqual(await self.mount.workspace(self.user,"/sales",True),"/sales")
        r=await self.client.post(m.LAUNCH,data={"destination":"/sales"},allow_redirects=False)
        self.assertEqual((r.status,r.headers["Location"]),(303,"/sales/mobile"))
        self.assertEqual((await self.client.post(m.LAUNCH,data={"destination":"/admin"},allow_redirects=False)).status,404)
        r=await self.client.get(m.CURRENT);self.assertEqual(r.status,200);d=await r.json()
        self.assertTrue(d["stale"]);self.assertIsNone(d["checks"]);self.assertIsNone(d["days"][0]["turnover"])
        self.assertEqual([x["key"] for x in d["days"][0]["points"]],["a"]);self.assertNotIn("Beta",str(d))
        self.assertEqual((await self.client.post("/api/portal/closed/sales/history",json={})).status,404)
        self.assertEqual((await self.client.post("/api/sales/iiko/emergency-sync",json={})).status,404)
    async def test_mobile_home_never_promotes_stale(self):
        r=await self.client.post(m.HOME,json={});self.assertEqual(r.status,200);d=await r.json()
        self.assertFalse(d["has_data"]);self.assertIsNone(d["turnover"]);self.assertIsNone(d["live_today"])
        self.mobile=False;self.assertEqual((await self.client.post(m.HOME,json={})).status,401)
    async def test_owner_network_hr_explicit_guest_denied(self):
        self.user=dict(self.user,is_super_admin=True,permissions={})
        self.assertEqual(len((await (await self.client.get(m.CURRENT)).json())["days"][0]["points"]),2)
        self.user=dict(self.user,is_super_admin=False,position="HR",permissions={"sales_access":True})
        self.assertEqual(len((await (await self.client.get(m.CURRENT)).json())["days"][0]["points"]),2)
        for u in (dict(self.user,permissions={}),dict(self.user,is_blocked=True),dict(self.user,is_fired=True),dict(self.user,position="GUEST"),dict(self.user,position="EMPLOYEE")):
            self.user=u
            self.assertEqual((await self.client.get(m.CURRENT)).status,403)
        self.user=None;self.assertEqual((await self.client.get(m.CURRENT)).status,401)
    async def test_scope_revocation_rechecked_before_response(self):
        first=self.rows;second=[dict(x) for x in first];second[0]["territory_manager_id"]=2
        self.read.side_effect=[first,second]
        self.assertEqual((await self.client.get(m.CURRENT)).status,403)
    async def test_source_roster_drift_holds(self):
        with self.assertRaises(Exception):scope.resolve(self.user,self.rows,("a",))
        self.rows[0]["active"]=False
        self.assertIsNone(await self.mount.workspace(self.user,"/sales",False))

@unittest.skipUnless(os.environ.get("SALES_DIRECTORY_FIXTURE")=="1","isolated PG only")
class Pg(unittest.TestCase):
    def test_exact_column_role_and_readonly(self):
        import psycopg2
        from contextlib import closing
        from employee_sales_directory import DirectoryPeer,ROLE
        def factory(user=ROLE):return psycopg2.connect(host="/mnt/wokker-db-secure/socket",port=55432,dbname="postgres",user=user,connect_timeout=3)
        with closing(factory("postgres")) as c,c,c.cursor() as q:
            q.execute("SELECT oid::bigint FROM pg_database WHERE datname=current_database()");oid=q.fetchone()[0]
        peer=DirectoryPeer(factory,oid);rows=peer.read_sync()
        self.assertEqual({r["key"] for r in rows if r["active"]},{"a","b","office"})
        with closing(factory()) as c,c,c.cursor() as q:
            with self.assertRaises(Exception):q.execute("SELECT password_hash FROM public.users")
            c.rollback()
        with closing(factory("postgres")) as c,c,c.cursor() as q:q.execute("GRANT SELECT(secret_note) ON public.restaurants TO "+ROLE)
        try:
            with self.assertRaises(Exception):peer.read_sync()
        finally:
            with closing(factory("postgres")) as c,c,c.cursor() as q:q.execute("REVOKE SELECT(secret_note) ON public.restaurants FROM "+ROLE)
class Contract(unittest.TestCase):
    def test_exact_caddy_and_default_mount(self):
        from pathlib import Path
        import hashlib
        import public_employee_sales_runtime as runtime
        root=Path(__file__).resolve().parents[2]
        raw=(root/"deploy/wokker-maintenance-off/Caddyfile.employee-sales-pilot").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),runtime.CADDY_SHA)
        data=raw.decode()
        for p in ("/sales /sales/mobile /api/portal/closed/sales/revenue-preview","/api/portal/launch /api/portal/sales/home-preview"):
            self.assertIn(p,data)
        for p in ("/api/sales/","/api/portal/closed/sales/history","/sales/*"):
            self.assertNotIn(p,data)
if __name__=="__main__":unittest.main()
