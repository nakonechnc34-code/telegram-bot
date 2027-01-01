import asyncio
import os
os.environ.setdefault('DATABASE_URL','postgresql://nobody@/no_legacy_db?host=/nonexistent-wokker-legacy')
os.environ.setdefault('ADMIN_PASSWORD','unused-sentinel-only-not-an-account')
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from multidict import CIMultiDict
import employee_personal_mobile as p
from psycopg2.extras import RealDictRow
ROOT=Path(__file__).resolve().parents[2]
USER=RealDictRow({"user_id":42,"position":"Сотрудник","full_name":"Fixture Name","restaurant_key":"a","is_blocked":False,"is_fired":False,"is_super_admin":False})
ROWS=[{"key":"a","name":"Fixture Point","active":True,"territory_manager_id":1},{"key":"b","name":"Other Point","active":False,"territory_manager_id":2}]
CONTACTS=[{"key":"a","name":"Fixture Point","active":True,"address":"Fixture Street","hours":"10-22","phone":"+70000000000","org":"123456"}]
class Personal(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.identity=AsyncMock(return_value=ROWS)
        self.contacts=AsyncMock(return_value=CONTACTS)
        self.mount=p.PersonalMobile(ROOT/"frontend",self.identity)
        self.session=AsyncMock(return_value=USER)
        self.mount.current=self.session
        async def old(request):raise AssertionError("legacy handler reached")
        app=web.Application(middlewares=[self.mount.middleware])
        for path in p.READS:app.router.add_get(path,old,allow_head=False)
        for path in p.POSTS:app.router.add_post(path,old)
        self.client=TestClient(TestServer(app));await self.client.start_server()
    async def asyncTearDown(self):await self.client.close()
    async def test_real_identity_only_old_page(self):
        r=await self.client.get(p.PROFILE);self.assertEqual(r.status,200)
        page=await r.text();self.assertIn('data-module="profile"',page);self.assertNotIn('data-module="restaurants"',page)
        r=await self.client.post(p.PROFILE_API,json={});self.assertEqual(r.status,200)
        self.assertEqual(await r.json(),{"profile":{"full_name":"Fixture Name","position":"Сотрудник","restaurant":"Fixture Point"},"identity_only":True})
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.assertEqual((await self.client.get(p.DIRECTORY)).status,404)
        self.assertEqual((await self.client.post(p.DIRECTORY_API,json={})).status,404)
        self.contacts.assert_not_called()
    async def test_no_session_no_profile(self):
        self.session.return_value=None
        r=await self.client.get(p.PROFILE,allow_redirects=False);self.assertEqual(r.status,303);self.assertEqual(r.headers["Location"],"/mobile")
        self.assertEqual((await self.client.post(p.PROFILE_API,json={})).status,401)
        self.identity.assert_not_called()
    async def test_profile_only_same_authority_and_no_client_uid(self):
        self.assertEqual((await self.client.post(p.PROFILE_API,json={"user_id":9})).status,400)
        self.session.side_effect=[USER,dict(USER,user_id=43)]
        self.assertEqual((await self.client.post(p.PROFILE_API,json={})).status,401)
    async def test_directory_only_real_qualified_contract(self):
        self.mount.contact_directory=self.contacts
        r=await self.client.get(p.PROFILE);self.assertIn('data-module="restaurants"',await r.text())
        r=await self.client.post(p.DIRECTORY_API,json={});self.assertEqual(r.status,200)
        self.assertEqual((await r.json())["items"][0]["org"],"123456")
        self.assertEqual((await self.mount.contacts(USER,True))["items"][0]["map_org"],"123456")
        self.contacts.return_value=[dict(CONTACTS[0],active=False)]
        self.assertEqual((await self.client.post(p.DIRECTORY_API,json={})).status,503)
    async def test_full_reader_uses_server_resolved_key_only(self):
        from employee_personal_read_peer import PersonalReadPeer
        reader=object.__new__(PersonalReadPeer)
        reader.profile=AsyncMock(return_value={"full_name":"Fixture Name","position":"Сотрудник","phone":"synthetic","birth_date":"1990-01-02","hire_date":"2020-03-04","restaurant":"Fixture Point","work_restaurants":None})
        reader.directory=AsyncMock(return_value=CONTACTS)
        self.mount.full_reader=reader
        with patch("routes.portal_session._request_db_key",return_value="a"*64):
            r=await self.client.post(p.PROFILE_API,json={});self.assertEqual(r.status,200)
            result=await r.json();self.assertEqual(result["profile"]["phone"],"synthetic");self.assertIs(result["personal_fields_only"],True)
            reader.profile.assert_awaited_once_with("a"*64,42)
            self.assertEqual((await self.client.post(p.DIRECTORY_API,json={"user_id":9})).status,400)
            r=await self.client.post(p.DIRECTORY_API,json={});self.assertEqual(r.status,200)
            reader.directory.assert_awaited_once_with("a"*64,42)
            reader.profile.return_value={"full_name":"Other","position":"Сотрудник"}
            self.assertEqual((await self.client.post(p.PROFILE_API,json={})).status,403)
    def test_exact_roles_and_independent_capability(self):
        self.assertEqual(p.nav(USER,True),{"profile":True,"directory":False})
        self.assertEqual(p.nav(USER,False,True),{"profile":False,"directory":False})
        guest=dict(USER,position="Тайный гость")
        self.assertEqual(p.nav(guest,True,True),{"profile":False,"directory":False})
        self.assertFalse(p.permitted(dict(USER,is_blocked=True)))
        self.assertFalse(p.permitted(dict(USER,is_fired=True)))
        self.assertFalse(p.permitted(dict(USER,position="Аудитор"),native=True))
        self.assertEqual(p.nav(USER,True,True),{"profile":True,"directory":True})
if __name__=="__main__":unittest.main()
