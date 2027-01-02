"""Original Admin identity shell and owner dashboard synthetic central auth."""
import asyncio,os,sys,unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import TestClient,TestServer
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"deploy/admin_service_off"),str(ROOT/"deploy/closed_portal_owner_off"),str(ROOT)]
import private_employee_launcher as shared
SECRET="0123456789abcdef"*4
shared.prepare(SECRET)
from routes import portal_session as central
from utils.native_employee_pilot import NativeEmployeePilot
import launcher
import admin_management_status as management
from admin_management_metrics_schema import validate,ENV_NAMES
OWNER=dict(user_id=1,login="adm01",full_name="Fixture Owner",position="Руководитель проекта",is_admin=True,is_super_admin=True,is_fired=False,is_blocked=False,permissions={},restaurant_key=None,additional_restaurant_keys=[],office_employee=False)
TU=dict(OWNER,user_id=2,login="ter02",full_name="Fixture TU",position="Территориальный управляющий",is_super_admin=False,permissions={"admin_access":True,"users_create":True})
OTHER=dict(OWNER,user_id=3,login="adm03",full_name="Other Admin")
STAFF=dict(TU,user_id=4,login="emp04",position="Сотрудник",is_admin=False,permissions={})
COOKIES={"A"*43:OWNER,"T"*43:TU,"B"*43:OTHER,"E"*43:STAFF,"m."+"M"*43:OWNER}
def denied(*a,**kw):raise AssertionError("legacy DB/login/provider unavailable")
class Backend(NativeEmployeePilot):
    def __init__(self):
        super().__init__(denied,denied)
        self.keyed={central._session_db_key(k,bytes.fromhex(SECRET)):v for k,v in COOKIES.items()}
    def session_user(self,key):return dict(self.keyed[key]) if key in self.keyed else None
def fixture():
    stamp=datetime.now(timezone.utc).isoformat();G=1073741824
    status=dict(format="WOKKER_MANAGEMENT_STATUS_V1",observed_at=stamp,units={k:dict(active="active",sub="running",result="success") for k in ("portal","sales_web","sales_reader","core")},releases={"sales-static-assets-v1":"APPLIED"},recent_marker_counts={"core":{"CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE":4,"PRIVATE_COMBINED_METRICS_STAGED":4,"WAIT_DURABLE_COOLDOWN":1,"STOP_APPROVED_UPDATE_DRAIN":0},"sales_web":{"SALES_STATIC_ASSETS_HOTFIX_HTTPS_READY_PRIMARY_WORKER_PRESERVED":1,"SALES_STATIC_ASSETS_HOTFIX_ROLLBACK_OLD_SIDECAR_READY_PRIMARY_WORKER_PRESERVED":0,"HOLD_SALES_STATIC_ASSETS_PORTAL_HOTFIX":0}},management_write_api=False,provider_calls=False)
    modules={k:dict(version=str(i+1)*40,verified_at=stamp,last_started_at=stamp,branch="pilot/example",cpu_tenths=54,ram_bytes=256*1024**2) for i,k in enumerate(status["units"])}
    metrics=dict(format="WOKKER_MANAGEMENT_METRICS_V2",observed_at=stamp,server=dict(cpu_tenths=374,ram=dict(total=8*G,used=4*G),disk=dict(system=dict(total=80*G,used=27*G,available=49*G),data=dict(total=20*G,used=2*G,available=18*G))),modules=modules,events=[dict(unit="core",marker="CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE",at=stamp)],environment={unit:[dict(name=name,configured=True if unit=="portal" else None,secret=secret) for name,secret in names.items()] for unit,names in ENV_NAMES.items()},github=dict(connected=True,auto_deploy=False,ci_required=True),management_write_api=False,provider_calls=False)
    return status,metrics
def make_app():
    return launcher.build_private(Backend(),1234,ROOT,launcher.MANIFEST,management.AdminManagementMount(1,enabled=True))
def headers(cookie=None,post=False):
    h={"Host":"wokkeruser.ru","X-Wokker-Verified-Client-IP":"127.0.0.1"}
    if cookie:h["Cookie"]=central.PORTAL_COOKIE_NAME+"="+cookie
    if post:h.update({"Origin":"https://wokkeruser.ru","X-Wokker-Portal":"admin"})
    return h
class Admin(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.patches=[patch("public_proxy_guard_off.native_peer",return_value=True),patch.object(management,"read",side_effect=lambda:fixture()[0]),patch.object(management,"read_metrics",side_effect=lambda:fixture()[1])]
        for p in self.patches:p.start()
        self.client=TestClient(TestServer(make_app()));await self.client.start_server()
    async def asyncTearDown(self):
        await self.client.close()
        for p in reversed(self.patches):p.stop()
    async def test_original_shell_and_role(self):
        r=await self.client.get("/admin",headers=headers("A"*43));self.assertEqual(r.status,200)
        page=await r.text();self.assertIn('meta name="wokker-portal" content="admin"',page);self.assertIn('/admin.js?v=admin-retired-attendance-20261229',page)
        r=await self.client.post("/api/admin/me",headers=headers("A"*43,True),json={});self.assertEqual(r.status,200);self.assertEqual((await r.json())["profile"]["full_name"],"Fixture Owner")
        r=await self.client.post("/api/admin/me",headers=headers("T"*43,True),json={});self.assertTrue((await r.json())["profile"]["territory_admin_limited"])
        self.assertEqual((await self.client.get("/admin",headers=headers("E"*43),allow_redirects=False)).status,303)
        self.assertEqual((await self.client.get("/admin",headers=headers("m."+"M"*43),allow_redirects=False)).headers["Location"],"/mobile")
        self.assertEqual((await self.client.post("/api/admin/permissions-list",headers=headers("A"*43,True),json={})).status,200)
        self.assertEqual((await self.client.post("/api/admin/permissions-list",headers=headers("T"*43,True),json={})).status,403)
    async def test_no_legacy_login_or_writes(self):
        for path in ("/api/admin/login","/api/auth/login","/api/portal/login","/api/portal/logout"):
            self.assertEqual((await self.client.post(path,headers=headers("A"*43,True),json={})).status,404)
        for path in ("/api/admin/users","/api/admin/set-permissions","/api/admin/user/password-reset","/api/admin/stoplists-draft/direct-tls-probe","/api/admin/vendor-reviews/dispatch"):
            self.assertEqual((await self.client.post(path,headers=headers("A"*43,True),json={})).status,503)
        self.assertEqual((await self.client.post("/api/admin/admins",headers=headers("T"*43,True),json={})).status,403)
        self.assertEqual((await self.client.post("/api/admin/users",headers=headers("T"*43,True),json={})).status,503)
        self.assertEqual((await self.client.post("/api/admin/me",headers=headers("A"*43),json={})).status,403)
        self.assertEqual((await self.client.post("/api/admin/me",headers={**headers("A"*43,True),"Authorization":"Bearer bypass"},json={})).status,400)
        self.assertEqual((await self.client.post("/api/admin/me",headers=headers("A"*43,True),json={"user_id":5})).status,400)
    async def test_management_owner_from_phone(self):
        mobile="m."+"M"*43
        r=await self.client.get("/management",headers=headers(mobile));self.assertEqual(r.status,200);self.assertIn("Состояние сервера",await r.text())
        for path in (management.PATH,management.METRICS):
            self.assertEqual((await self.client.get(path,headers=headers(mobile))).status,200)
            self.assertEqual((await self.client.get(path,headers=headers("B"*43))).status,403)
            self.assertEqual((await self.client.get(path,headers=headers())).status,401)
            self.assertEqual((await self.client.post(path,headers=headers("A"*43,True),json={})).status,404)
        self.assertEqual((await self.client.get("/management",headers=headers("T"*43))).status,403)
        with patch.object(management,"read_metrics",side_effect=RuntimeError("HOLD")):
            self.assertEqual((await self.client.get(management.METRICS,headers=headers(mobile))).status,503)
    def test_inventory_and_metrics_strict(self):
        d=launcher.verify_manifest(ROOT,launcher.MANIFEST);self.assertEqual(len(d["routes"]),126)
        q=fixture()[1];validate(q)
        with self.assertRaises(RuntimeError):validate(dict(q,commands=["danger"]))
        q2=fixture()[1];q2["environment"]["portal"][0]["value"]="secret";
        with self.assertRaises(RuntimeError):validate(q2)
        with self.assertRaises(RuntimeError):validate(dict(q,events=[dict(unit="core",marker="raw secret",at=q["observed_at"])]))
if __name__=="__main__":unittest.main()
