from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch,AsyncMock,Mock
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
        import employee_sales_directory_peer as helper
        class P:
            @staticmethod
            def pg(sql):
                with closing(factory("postgres")) as c:
                    c.autocommit=True
                    with c.cursor() as q:
                        q.execute(sql)
                        if q.description is None:return ""
                        def fmt(x):return "t" if x is True else "f" if x is False else str(x)
                        return "\n".join("|".join(fmt(x) for x in row) for row in q.fetchall())
        helper.verify_role(P,"a"*64,True)
        P.pg("ALTER ROLE "+ROLE+" NOLOGIN CONNECTION LIMIT 0;");helper.verify_role(P,"a"*64,False)
        P.pg("ALTER ROLE "+ROLE+" LOGIN CONNECTION LIMIT 2;");helper.verify_role(P,"a"*64,True)
        # Actual disposable PostgreSQL role/grants removal; HBA bytes are
        # synthetic because live fixture auth is intentionally local trust.
        P.HBA="hba";P.IDENT="ident";P.HBA_PREFIX=b"# existing native peer\n"
        hb=P.HBA_PREFIX+b"local all all reject\n";ib=b"existing native map\n"
        nh,ni=helper.candidate(P,hb,ib);P.files={P.HBA:nh,P.IDENT:ni}
        P.config=staticmethod(lambda path:(P.files[path],None))
        def atomic(path,expected,new,meta):
            self.assertEqual(P.files[path],expected);P.files[path]=new
        P.atomic=staticmethod(atomic);P.reload=staticmethod(lambda:None);P.verify_map=staticmethod(lambda:None)
        helper.rollback(P,"a"*64,hb,ib)
        self.assertFalse(helper.exists(P));self.assertEqual(P.files,{P.HBA:hb,P.IDENT:ib})
class WholeNativeRouter(unittest.IsolatedAsyncioTestCase):
    async def test_real_legacy_duplicate_reproduction_and_exact_isolated_routes(self):
        import private_employee_launcher as launch
        # Import the real portal only under the same inert non-existent socket
        # and development flags used by the production isolated launcher.
        fixture_env=dict(launch.FLAGS,DATABASE_URL="postgresql://nobody@/no_legacy_db?host=/nonexistent-wokker-legacy",ADMIN_PASSWORD="unused-sentinel-only-not-an-account",WOKKER_PORTAL_SESSION_SECRET="0123456789abcdef"*4)
        with patch.dict(os.environ,fixture_env,clear=False):
            from routes import portal_pilot
            from utils.native_employee_pilot import NativeEmployeePilot
        forbidden=Mock(side_effect=AssertionError("anonymous route must not touch database"))
        backend=NativeEmployeePilot(forbidden,forbidden)
        preview=object.__new__(BoundPreview);preview.read=lambda:fixture()
        directory=AsyncMock(side_effect=AssertionError("anonymous route must not read directory"))
        mount=m.EmployeeSalesMount(preview,scope.EmployeeSalesScope(directory))
        flags=fixture_env
        def count(app,method,path):return sum(r.method==method and r.resource.canonical==path for r in app.router.routes())
        async def status(app,path,method="GET"):
            client=TestClient(TestServer(app));await client.start_server()
            try:
                r=await client.request(method,path,headers={"Host":launch.HOST,"Origin":launch.ORIGIN},allow_redirects=False)
                return r.status
            finally:await client.close()
        with patch.dict(os.environ,flags,clear=False):
            legacy=web.Application()
            self.assertTrue(portal_pilot.register_portal_pilot(legacy,employee_pilot=backend,employee_workspace_filter=mount.workspace))
            self.assertEqual(count(legacy,"GET","/sales/mobile"),1)
            mount.mount(legacy)
            self.assertEqual(count(legacy,"GET","/sales/mobile"),2)
            self.assertEqual(count(legacy,"POST","/api/portal/sales/home-preview"),2)
            self.assertEqual(await status(legacy,"/sales/mobile"),303)
            current=launch.build(backend,sales_mount=mount)
            for method,path in (("GET","/sales"),("GET","/sales/mobile"),("GET",m.CURRENT),("POST",m.LAUNCH),("POST",m.HOME)):
                self.assertEqual(count(current,method,path),1)
            self.assertEqual(count(current,"GET","/portal-pilot/sales"),0)
            client=TestClient(TestServer(current));await client.start_server()
            try:
                headers={"Host":launch.HOST,"Origin":launch.ORIGIN}
                for path in ("/api/portal/session","/api/portal/workspace","/api/portal/mobile/workspace","/sales","/sales/mobile",m.CURRENT):
                    r=await client.get(path,headers=headers,allow_redirects=False);self.assertEqual(r.status,401,path)
                r=await client.post(m.HOME,json={},headers=headers,allow_redirects=False);self.assertEqual(r.status,401)
                r=await client.get("/portal-pilot/sales",headers=headers,allow_redirects=False);self.assertEqual(r.status,404)
            finally:await client.close()
            with self.assertRaises(TypeError):portal_pilot.register_portal_pilot(web.Application(),isolated_sales_mount=True)
        forbidden.assert_not_called();directory.assert_not_awaited()
class Contract(unittest.TestCase):
    def test_exact_caddy_and_default_mount(self):
        from pathlib import Path
        import hashlib
        import public_employee_sales_durable_runtime as runtime
        root=Path(__file__).resolve().parents[2]
        raw=(root/"deploy/wokker-maintenance-off/Caddyfile.employee-sales-pilot").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),runtime.CADDY_SHA)
        data=raw.decode()
        for p in ("/sales /sales/mobile /api/portal/closed/sales/revenue-preview","/api/portal/launch /api/portal/sales/home-preview"):
            self.assertIn(p,data)
        for p in ("/api/sales/","/api/portal/closed/sales/history","/sales/*"):
            self.assertNotIn(p,data)
class DurableContract(unittest.TestCase):
    def test_receipt_requires_same_auth_receipt_and_distinct_approval(self):
        import public_employee_sales_durable_runtime as rt
        from pathlib import Path
        now=datetime.now(timezone.utc);auth={"public_approval_pin":"a"*64};raw=b"native-auth-private-fixture"
        v=dict(format="WOKKER_EMPLOYEE_SALES_DURABLE_PREVIEW_V1",mode="EXISTING_NATIVE_EMPLOYEE_SCOPED_REVENUE_DURABLE",runtime_uid=19002,runtime_gid=19002,
          auth_entry_receipt_sha256=rt.sha(raw),directory_peer_receipt_sha256="b"*64,preview_path="/mnt/wokker-db-secure/sales-employee-preview-v1/preview.json",
          preview_sha256="c"*64,transfer_receipt_sha256="d"*64,public_approval_pin="e"*64,caddy_config_sha256=rt.CADDY_SHA,
          runtime_source_sha256=rt.sha(Path(rt.__file__).read_bytes()),created_at=now.isoformat(),release_plan_pin="f"*64,
          public_ingress=True,sales_public=True,metrics_qualified=False,business_writes=False,historical_peer_enabled=False)
        import json
        self.assertEqual(rt.parse(json.dumps(v).encode(),raw,auth,now),v)
        for k,bad in (("public_approval_pin","a"*64),("auth_entry_receipt_sha256","1"*64),("business_writes",True),("metrics_qualified",True),("expires_at",now.isoformat())):
            with self.assertRaises(RuntimeError):rt.parse(json.dumps(dict(v,**{k:bad})).encode(),raw,auth,now)
    def test_source_pins_and_fixed_dropin(self):
        import employee_sales_durable_operator as op
        from pathlib import Path
        root=Path(__file__).resolve().parents[2]
        for name,pin in op.SOURCES.items():
            p=root/"routes"/name if name=="portal_pilot.py" else root/"deploy/wokker-maintenance-off"/name if name.startswith("Caddyfile.") else root/"deploy/closed_portal_owner_off"/name
            self.assertEqual(op.sha(p.read_bytes()),pin)
        self.assertIn(b"ExecStart=\nExecStart=",op.DROP_BODY)
        self.assertIn(b"ExecStop=\nExecStop=",op.DROP_BODY)
        self.assertNotIn(b"session_secret",op.DROP_BODY)
        source=Path(op.__file__).read_text()
        self.assertNotIn("DELETE FROM central_employee",source)
        self.assertNotIn("op.revoke(",source)
        self.assertNotIn("op.restore(",source)
    def test_exact_shadow_mount_manifest_no_live_socket(self):
        import employee_sales_durable_operator as opmod
        import public_employee_sales_durable_runtime as runtime
        from pathlib import Path
        op=SimpleNamespace(PG="/mnt/wokker-db-secure/socket",HTTP=Path("/run/wokker-employee-public/portal.sock"),NAME="wokker-employee-public-browser")
        plan={"base_image_id":"sha256:"+"a"*64}
        public=opmod.runtime_args(op,plan);shadow=opmod.runtime_args(op,plan,shadow=True)
        binds=lambda a:{v.split(":")[1]:v.split(":")[2] for i,v in enumerate(a) if i and a[i-1]=="-v"}
        mount=binds(shadow)
        self.assertTrue(all(mount.get("/app/"+p)=="ro" for p in runtime.PINS))
        self.assertEqual(mount["/app/deploy/closed_portal_owner_off/sales_private_mount.py"],"ro")
        self.assertNotIn(str(op.HTTP.parent),mount);self.assertEqual(binds(public)[str(op.HTTP.parent)],"rw")
        self.assertEqual(mount[str(opmod.SHADOW_HTTP.parent)],"rw")
        self.assertIn("--shadow-http",shadow);self.assertNotIn("--shadow-http",public)
        self.assertIn("wokker-employee-sales-shadow-v3",shadow);self.assertNotIn(op.NAME,shadow)
        self.assertEqual(shadow[shadow.index("--network")+1],"none")
    def test_socket_creation_acl_ready_race_is_bounded(self):
        import stat
        import employee_sales_durable_operator as opmod
        socket=lambda mode:SimpleNamespace(st_mode=stat.S_IFSOCK|mode,st_uid=19002,st_gid=19002)
        early,ready=socket(0o600),socket(0o660)
        http=SimpleNamespace(lstat=Mock(side_effect=[early,ready,ready]))
        op=SimpleNamespace(HTTP=http,ACL_XATTR="fixture",NAME="fixture",acl=lambda *a:b"acl",docker=Mock(side_effect=[b"partial",b"PUBLIC_EMPLOYEE_SALES_DURABLE_SCOPED_REVENUE_ONLY_PRECHECK_OK PUBLIC_EMPLOYEE_DURABLE_ENTRY_ONLY_UNIX_PROXY_READY"]))
        child=SimpleNamespace(poll=lambda:None)
        with patch.object(opmod.os.path,"lexists",return_value=True),patch.object(opmod.os,"getxattr",return_value=b"acl"),patch.object(opmod.time,"sleep"):
            self.assertIs(opmod.wait_ready_socket(op,99,child),ready)
        self.assertEqual(http.lstat.call_count,3)
    def test_shadow_refuses_cookie_and_any_write(self):
        import asyncio
        import public_employee_sales_durable_runtime as runtime
        from multidict import CIMultiDict
        handler=AsyncMock(return_value=web.Response(status=401))
        for method,headers in (("POST",{}),("GET",{"Cookie":"fixture"}),("GET",{"Authorization":"fixture"})):
            request=SimpleNamespace(method=method,headers=CIMultiDict(headers))
            self.assertEqual(asyncio.run(runtime.anonymous_shadow_only(request,handler)).status,403)
        handler.assert_not_awaited()
        req=SimpleNamespace(method="GET",headers=CIMultiDict())
        self.assertEqual(asyncio.run(runtime.anonymous_shadow_only(req,handler)).status,401)
        handler.assert_awaited_once()
    def test_caddy_shadow_only_loopback_same_exact_routes(self):
        import employee_sales_durable_operator as opmod
        from pathlib import Path
        path=Path(__file__).resolve().parents[2]/"deploy/wokker-maintenance-off/Caddyfile.employee-sales-pilot"
        before=path.read_bytes();after=opmod.caddy_shadow_config(before,39193)
        self.assertIn(b"http://wokkeruser.ru:39193 {\n    bind 127.0.0.1",after)
        self.assertIn(b"reverse_proxy unix//run/wokker-employee-sales-shadow-http-v3/portal.sock",after)
        self.assertEqual(after.replace(b"http://wokkeruser.ru:39193 {\n    bind 127.0.0.1",b"wokkeruser.ru {").replace(b"reverse_proxy unix//run/wokker-employee-sales-shadow-http-v3/portal.sock",b"reverse_proxy unix//run/wokker-employee-public/portal.sock"),before)
        self.assertIn(b"admin off",after)
    def test_protected_status_diagnostic_does_not_weaken_gate(self):
        import employee_sales_durable_operator as opmod
        import io
        from contextlib import redirect_stdout
        def probe(path,mobile=False,location=None):
            if path=="/":return (303,b"") if mobile else (200,b'<form id="login"')
            if path=="/mobile":return 200,b'id="login"'
            return (404 if path=="/sales/mobile" else 401),b""
        out=io.StringIO()
        with redirect_stdout(out),self.assertRaises(RuntimeError):opmod.probes(SimpleNamespace(),probe,"SHADOW_CADDY")
        self.assertIn("EMPLOYEE_SALES_ANON_GATE SHADOW_CADDY /sales/mobile 404",out.getvalue())
        self.assertEqual(out.getvalue().count("EMPLOYEE_SALES_ANON_GATE"),6)
    def test_shadow_precedes_any_employee_outage(self):
        import inspect
        import employee_sales_durable_operator as opmod
        src=inspect.getsource(opmod.transition)
        self.assertLess(src.index("shadow_check("),src.index("entry_stopped=True"))
        self.assertLess(src.index("if STATE==SHADOW_STATE:"),src.index("entry_stopped=True"))
        self.assertLess(src.index("entry_stopped=True"),src.index("DROP.parent.mkdir("))
        self.assertIn("helper.rollback(p,pp,hb,ib)",src)
        shadow=inspect.getsource(opmod.shadow_check)
        for p in ("ProtectSystem=strict","NoNewPrivileges=true","PrivateTmp=true","ProtectHome=true","ReadWritePaths=/run","RuntimeMaxSec=120"):
            self.assertIn(p,shadow)
    def test_restore_order_original_entry_not_maintenance(self):
        import employee_sales_durable_operator as opmod
        from pathlib import Path
        import tempfile
        events=[]
        class Cmd:
            returncode=0
        with tempfile.TemporaryDirectory() as d:
            drop=Path(d)/"service.d"/"sales.conf";drop.parent.mkdir();drop.write_bytes(opmod.DROP_BODY)
            old=b"old";new=b"new";state=Path(d)/"state"
            config=[new]
            def raw(q,*args):
                if q==drop:return opmod.DROP_BODY
                if Path(q).name=="old-Caddyfile":return old
                return b"backup"
            def cmd(args,**kw):events.append(tuple(args));return Cmd()
            def replace(a,b,meta):events.append("caddy_restore");config[0]=b
            b=SimpleNamespace(command=cmd,SERVICE="employee.service",dbgate=lambda *a:events.append("old_db_proof"),probes=lambda *a:events.append("old_https_proof"),RUN=Path(d))
            (Path(d)/"ready.json").write_text("{}")
            op=SimpleNamespace(stop_exact=lambda *a:events.append("stop_container"),config=lambda:(config[0],None),replace_config=replace,caddy_binary=lambda *a:None,SERVICE="caddy.service")
            helper=SimpleNamespace(exists=lambda p:True,rollback=lambda *a:events.append("peer_restore"))
            q={"plan_pin":"a"*64,"plan":{"old_caddy_sha256":opmod.sha(old),"new_caddy_sha256":opmod.sha(new)}}
            st={"plan":{"caddy_binary_sha256":"b"*64}}
            with patch.object(opmod,"DROP",drop),patch.object(opmod,"STATE",state),patch.object(opmod,"raw",side_effect=raw),patch.object(opmod,"cleanup"),patch.object(opmod,"durable_active",side_effect=lambda *a:events.append("old_entry_ready")):
                opmod.restore_entry(q,b,st,op,None,None,{"local_config_id":"fixture"},{},helper)
            self.assertFalse(drop.exists());self.assertEqual(config[0],old)
            self.assertLess(events.index("peer_restore"),events.index("caddy_restore"))
            self.assertLess(events.index("caddy_restore"),events.index(("systemctl","start","employee.service")))
            self.assertIn("old_https_proof",events)
            self.assertLess(events.index(("systemctl","reset-failed","employee.service")),events.index(("systemctl","start","employee.service")))
    def test_additive_peer_map_and_role(self):
        import employee_sales_directory_peer as p
        old=b"# old native peer\nlocal postgres old peer map=old\n"
        h=SimpleNamespace(HBA_PREFIX=old);tail=b"local all all reject\n";ident=b"old locked oldUser\n"
        a,b=p.candidate(h,old+tail,ident)
        self.assertEqual(a,old+p.PREFIX+tail);self.assertEqual(b,ident+p.SUFFIX)
        self.assertNotIn(b"trust",p.PREFIX);self.assertIn(b"peer map=",p.PREFIX)
        self.assertIn("SELECT(key,name,force_status,territory_manager_id)",p.create_sql("a"*64))
        self.assertNotIn("password_hash",p.create_sql("a"*64))
        with self.assertRaises(RuntimeError):p.candidate(h,a,b)
if __name__=="__main__":unittest.main()
