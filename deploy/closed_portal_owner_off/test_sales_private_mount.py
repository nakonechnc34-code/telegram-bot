from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch,AsyncMock
import sys
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from zoneinfo import ZoneInfo
import sales_private_mount as m
import sales_private_materialize as material
import core_network_revenue_release as r
from test_core_sales_private_transfer import Transfer

def doc():
    f=Transfer();f.setUp()
    import core_sales_private_transfer as t
    raw=r.decode(f.files[t.NETWORK,"index.json"])
    c=r.decode(f.files[t.NETWORK,raw["result_sha256"]+".json"])
    observed=r.utc(c["observed_at"])
    proof=t.verify(f.read,f.indexpin,f.scopepin,observed)
    return material.build(f.read,f.indexpin,f.scopepin,r.sha(r.enc(proof)),f.now)
class Fixture(unittest.TestCase):
    def test_exact_transfer_and_scope(self):
        v=doc();raw=r.enc(v);self.assertEqual(m.check(raw,r.sha(raw)),v)
        keys=tuple(sorted(v["names"]));result=m.scoped(v,keys,datetime.now(timezone.utc))
        self.assertEqual(sum(d["present"] for d in result["days"]),22)
        self.assertEqual(sum(d["unknown"] for d in result["days"]),6)
        self.assertIsNone(result["days"][0]["turnover"]);self.assertIsNone(result["checks"])
        self.assertFalse(result["publication_allowed"])
        one=m.scoped(v,("0",),datetime.now(timezone.utc))
        self.assertEqual(len(one["days"][0]["points"]),1)
        self.assertIsNone(one["days"][0]["turnover"])
        self.assertNotIn("Restaurant 1",m.page(one))
        with self.assertRaises(Exception):m.scoped(v,("outside",),datetime.now(timezone.utc))
    def test_materializer_rejects_unknown_receipt(self):
        f=Transfer();f.setUp()
        with self.assertRaises(Exception):material.build(f.read,f.indexpin,f.scopepin,"a"*64,f.now)
    def test_unknown_not_zero_and_stale(self):
        v=doc();now=datetime.now(timezone.utc)+timedelta(days=1)
        x=m.scoped(v,tuple(sorted(v["names"])),now)
        self.assertTrue(x["stale"]);self.assertIn("устаревшие",m.page(x))
        self.assertIn("Нет подтверждённых данных",m.page(x))
        self.assertIn("Неполное покрытие",m.page(x))
        self.assertNotIn("0.00 ₽</td>",m.page(x).replace("10.00 ₽</td>",""))
class Route(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.v=doc()
        preview=object.__new__(m.BoundPreview);preview.read=lambda:self.v
        self.mount=m.OwnerSalesMount(preview,101)
        self.user={"user_id":101,"is_super_admin":True,"is_blocked":False,"is_fired":False}
        self.session=SimpleNamespace(get_portal_session_user=AsyncMock(side_effect=lambda req:self.user),_staff_account=lambda u:bool(u))
        self.modules=patch.dict(sys.modules,{"routes":SimpleNamespace(portal_session=self.session,portal_sales=SimpleNamespace(sales_allowed=lambda u:True))})
        self.modules.start()
        self.app=web.Application()
        self.mount.mount(self.app);self.client=TestClient(TestServer(self.app));await self.client.start_server()
    async def asyncTearDown(self):
        await self.client.close();self.modules.stop()
    async def test_native_owner_and_no_alternative_routes(self):
        res=await self.client.get(m.PAGE);self.assertEqual(res.status,200);self.assertIn("Закрытая проверка",await res.text())
        res=await self.client.get(m.CURRENT);self.assertEqual(res.status,200);self.assertIsNone((await res.json())["checks"])
        res=await self.client.get(m.ALIAS,allow_redirects=False);self.assertEqual(res.status,303);self.assertEqual(res.headers["Location"],m.PAGE)
        res=await self.client.post(m.LAUNCH,data={"destination":m.ALIAS},allow_redirects=False);self.assertEqual(res.status,303);self.assertEqual(res.headers["Location"],m.PAGE)
        self.assertEqual((await self.client.post(m.LAUNCH,data={"destination":"/admin"},allow_redirects=False)).status,404)
        res=await self.client.post(m.HISTORY,json={});self.assertEqual(res.status,503)
        self.assertEqual((await self.client.post("/api/sales/iiko/emergency-sync",json={})).status,404)
        self.user=None;self.assertEqual((await self.client.get(m.CURRENT)).status,401)
        self.user={"user_id":202,"is_super_admin":True,"is_blocked":False,"is_fired":False}
        self.assertEqual((await self.client.get(m.CURRENT)).status,403)
    async def test_recheck_deny_after_read(self):
        self.session.get_portal_session_user.side_effect=[self.user,None]
        self.assertEqual((await self.client.get(m.CURRENT)).status,401)
class Workspace(unittest.TestCase):
    def test_exact_native_desktop_and_mobile_link_remap_only(self):
        import launcher
        mount=SimpleNamespace(preview=SimpleNamespace(read=lambda:{}),allowed=lambda user,doc:("one",) if user else ())
        for native in ("/sales","/sales/mobile"):
            self.assertEqual(launcher.released_sales_link({"sales":native,"admin":"/admin"},mount,{"owner":True}),{"sales":native})
        self.assertEqual(launcher.released_sales_link({"sales":"/evil"},mount,{"owner":True}),{})
        self.assertEqual(launcher.released_sales_link({"sales":"/sales"},mount,None),{})
        self.assertEqual(launcher.released_sales_link({"sales":"/sales"},None,{"owner":True}),{})
class History(unittest.IsolatedAsyncioTestCase):
    async def test_history_outside_and_current_held(self):
        from sales_legacy_history import LegacyHistoryReader
        reader=LegacyHistoryReader(None,database_oid=5,protected_freeze_pin="a"*64,role_receipt_pin="b"*64)
        today=datetime.now(ZoneInfo("Europe/Moscow")).date()
        with self.assertRaises(Exception):await reader.read(today,today,("a",),("a",))
        with self.assertRaises(Exception):await reader.read(today-timedelta(days=3),today-timedelta(days=3),("b",),("a",))
if __name__=="__main__":unittest.main()
