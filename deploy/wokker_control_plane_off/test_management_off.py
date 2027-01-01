import asyncio,json,os,tempfile,unittest,sys,types
from pathlib import Path
from unittest.mock import patch
from subprocess import CompletedProcess
from datetime import datetime,timezone
from aiohttp import web
from psycopg2.extras import RealDictRow
import wokkerctl_off as m
import owner_management_status_off as a
HERE=Path(__file__).resolve().parents[1]
KEY="sales-static-assets-v1"
R=m.RELEASES[KEY]
def fixture_fetch(url):
    if url.startswith("https://raw.githubusercontent.com/"):
        return (HERE/"sales_full_read_off"/url.rsplit("/",1)[1]).read_bytes()
    if "/pulls/" in url:return m.enc({"number":R["pr"],"head":{"sha":R["commit"],"repo":{"full_name":m.REPO}}})
    run=url.split("/runs/")[1].split("/")[0]
    if url.endswith("/jobs"):return m.enc({"jobs":[{"name":R["ci"][run],"id":123,"run_id":int(run),"status":"completed","conclusion":"success"}]})
    return m.enc({"id":int(run),"head_sha":R["commit"],"event":"pull_request","status":"completed","conclusion":"success"})
class Management(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.p=Path(self.temp.name);os.chmod(self.p,0o700);self.patch=patch.object(m,"BASE",self.p);self.patch.start()
    def tearDown(self):self.patch.stop();self.temp.cleanup()
    def stage(self):
        m.prepare(KEY,fixture_fetch);return self.p/KEY
    def test_generic_bundle_transfer_off_no_execution(self):
        plan=dict(format="WOKKER_STAGE_ONLY_PUBLIC_BUNDLE_V1",repo=m.REPO,pr=R["pr"],commit=R["commit"],ci=R["ci"],files={"deploy/sales_full_read_off/"+n:h for n,h in R["files"].items()})
        f=self.p/"plan.json";m.write(f,m.enc(plan))
        with patch.object(m,"exact_operator",side_effect=AssertionError):m.stage_bundle(f,fixture_fetch)
        dst=self.p/("bundle-"+m.sha(m.enc(plan)));receipt=m.dec(m.raw(dst/"staged.json"))
        self.assertFalse(receipt["execution_allowed"]);self.assertFalse(receipt["activation_allowed"])
        self.assertEqual(receipt["files"],3)
        bad=self.p/"bad.json";plan["files"]={"deploy/../escape":"a"*64};m.write(bad,m.enc(plan))
        with self.assertRaises(RuntimeError):m.stage_bundle(bad,fixture_fetch)
    def test_v2_remote_manifest_multiple_jobs_and_exact_root_assets(self):
        ci={"99":["browser","pg17"]};commit="b"*40
        files={"db.py":b"public source","assets/report-fonts/NotoSans-Regular.ttf":b"public font fixture"}
        q=dict(format="WOKKER_STAGE_ONLY_PUBLIC_BUNDLE_V2",repo=m.REPO,pr=99,commit=commit,ci=ci,files={k:m.sha(v) for k,v in files.items()})
        b=m.enc(q);manpath="deploy/wokker_control_plane_off/manifests/fixture.json";mancommit="c"*40
        fail=False
        def fetch(url,limit=None):
            if url.endswith("/"+manpath):return b
            if "/pulls/" in url:return m.enc({"number":99,"head":{"sha":commit,"repo":{"full_name":m.REPO}}})
            if url.endswith("/runs/99"):return m.enc({"id":99,"head_sha":commit,"event":"pull_request","status":"completed","conclusion":"success"})
            if url.endswith("/jobs"):return m.enc({"jobs":[{"name":"browser","id":1,"run_id":99,"status":"completed","conclusion":"success"},{"name":"pg17","id":2,"run_id":99,"status":"completed","conclusion":"failure" if fail else "success"}]})
            return files[url.split("/"+commit+"/")[1]]
        with self.assertRaises(RuntimeError):m.pinned_bundle(mancommit,manpath,"a"*64,fetch)
        fail=True
        with self.assertRaises(RuntimeError):m.pinned_bundle(mancommit,manpath,m.sha(b),fetch)
        fail=False;m.pinned_bundle(mancommit,manpath,m.sha(b),fetch)
        stage=self.p/("bundle-"+m.sha(b));self.assertEqual(m.raw(stage/"source"/"db.py"),files["db.py"])
        self.assertEqual(len(m.dec(m.raw(stage/"ci.json"))["jobs"]),2)
        q["files"]={"config.py":"a"*64}
        with self.assertRaises(RuntimeError):m.parse_bundle(m.enc(q))
    def test_exact_source_ci_and_duplicate_or_tampered_denied(self):
        p=self.stage();self.assertEqual(m.state(p)["phase"],"STAGED");m.verify_stage(p,R)
        with self.assertRaises(RuntimeError):m.prepare(KEY,fixture_fetch)
        (p/"source"/"native_gateway_public_assets.py").write_text("wrong")
        with self.assertRaises(RuntimeError):m.verify_stage(p,R)
    def test_ci_failure_does_not_stage(self):
        def bad(url):
            b=fixture_fetch(url)
            if "/runs/" in url and not url.endswith("/jobs"):
                q=m.dec(b);q["head_sha"]="a"*40;return m.enc(q)
            return b
        with self.assertRaises(RuntimeError):m.prepare(KEY,bad)
        self.assertFalse((self.p/KEY).exists())
    def fake_review(self,p):
        plan=dict(format="WOKKER_SALES_STATIC_ASSETS_HOTFIX_REVIEW_V1",scope="TRUSTED_NATIVE_REALDICTROW_AND_IMMUTABLE_PUBLIC_ASSETS_ONLY",operator_sha256=R["files"][R["operator"]],provider_calls=False,business_writes=False,session_revoke=False,primary_restart=False,caddy_restart=False,sidecar_restart=True)
        pin=m.sha(m.enc(plan));q=dict(plan=plan,plan_pin=pin)
        def run(path,r,mode,extra):
            self.assertEqual(mode,"review");self.assertEqual(extra,["--output-dir",str(p/"review")])
            m.write(p/"review"/"review.json",m.enc(q))
            return CompletedProcess([],0,(R["review_marker"]+" "+pin+"\n").encode(),b"untrusted log must not persist")
        with patch.object(m,"exact_operator",run):m.review(KEY)
        return pin
    def test_core_active_blocks_and_no_permit_blocks(self):
        p=self.stage();pin=self.fake_review(p)
        with patch.object(m,"unit_state",return_value={"active":"active","sub":"running","result":"success"}),patch.object(m,"exact_operator",side_effect=AssertionError):
            with self.assertRaises(RuntimeError):m.apply(KEY,"Sentinel_fixture")
        self.assertEqual(m.state(p)["phase"],"REVIEWED")
        with patch.object(m,"unit_state",return_value={"active":"inactive","sub":"dead","result":"success"}),patch.object(m,"exact_operator",side_effect=AssertionError):
            with self.assertRaises(FileNotFoundError):m.apply(KEY,"Sentinel_fixture")
    def test_exact_approved_queue_and_rollback(self):
        p=self.stage();pin=self.fake_review(p);permit=dict(format="WOKKER_LOCAL_ACTIVATION_PERMIT_V1",release=KEY,commit=R["commit"],plan_pin=pin,approval_reference="Sentinel_fixture",expires_unix=int(m.time.time())+600,allow_exact_operator=True,core_update_boundary_authorized=True,provider_calls=False,core_restart=False)
        m.write(p/"activation-permit.json",m.enc(permit))
        def run(path,r,mode,extra):
            self.assertEqual(m.state(path)["phase"],"APPLY_IN_PROGRESS")
            self.assertEqual(mode,"activate");self.assertEqual(extra,["--review-receipt",str(p/"review"/"review.json"),"--approved-plan",pin,"--approval-ref","Sentinel_fixture"])
            return CompletedProcess([],78,(R["rollback_marker"]+"\n").encode(),b"not disclosed")
        with patch.object(m,"unit_state",return_value={"active":"inactive","sub":"dead","result":"success"}),patch.object(m,"exact_operator",run),patch("sys.stdin.isatty",return_value=True),patch("builtins.input",return_value="1"):
            with self.assertRaises(RuntimeError):m.apply(KEY,"Sentinel_fixture")
        self.assertEqual(m.state(p)["phase"],"ROLLED_BACK")
        self.assertNotIn("not disclosed",(p/"state.json").read_text())
        with self.assertRaises(RuntimeError):m.apply(KEY,"Sentinel_fixture")
    def test_no_shell_execution_template(self):
        p=self.stage()
        def run(argv,**kw):
            self.assertEqual(argv,["/usr/bin/python3","-I","-B",str(p/R["operator"]),"review","--source-dir",str(p/"source"),"--output-dir",str(p/"review")])
            self.assertNotIn("shell",kw);return CompletedProcess(argv,0,b"",b"")
        with patch.object(m.subprocess,"run",run):m.exact_operator(p,R,"review",["--output-dir",str(p/"review")])
    def test_status_exact_redacted(self):
        with patch.object(m,"unit_state",return_value=dict(active="active",sub="running",result="success")),patch.object(m.subprocess,"run",return_value=CompletedProcess([],0,b"WAIT_DURABLE_COOLDOWN SECRET_SHOULD_NOT_APPEAR\nother private data\n",b"")):
            q=m.status()
        self.assertEqual(a.validate(q)["recent_marker_counts"]["core"]["WAIT_DURABLE_COOLDOWN"],1)
        self.assertNotIn("SECRET_SHOULD_NOT_APPEAR",str(q))
        self.assertFalse(q["management_write_api"])
class OwnerStatus(unittest.IsolatedAsyncioTestCase):
    async def test_native_current_owner_only_and_read_recheck(self):
        from aiohttp.test_utils import TestClient,TestServer
        import routes
        central=types.ModuleType("routes.portal_session")
        state={"user":None,"checks":0,"revoke":False}
        async def current(req):
            state["checks"]+=1
            if state["revoke"] and state["checks"]==2:return None
            return state["user"]
        central.get_portal_session_user=current;central._staff_account=lambda u:True
        app=web.Application()
        with self.assertRaises(RuntimeError):a.mount(app,1)
        a.mount(app,1,enabled=True)
        status={"format":"fixture"}
        with patch.dict(sys.modules,{"routes.portal_session":central}),patch.object(routes,"portal_session",central,create=True),patch.object(a,"read",return_value=status):
            async with TestClient(TestServer(app)) as c:
                url="/api/portal/owner/management/status";self.assertEqual((await c.get(url)).status,401)
                user=RealDictRow([("user_id",2),("is_super_admin",True),("is_blocked",False),("is_fired",False)])
                state["user"]=user;self.assertEqual((await c.get(url)).status,403)
                user["user_id"]=1;self.assertEqual((await c.get(url)).status,200)
                user["is_blocked"]=True;self.assertEqual((await c.get(url)).status,403)
                user["is_blocked"]=False;self.assertEqual((await c.post(url,json={})).status,405)
                state.update(checks=0,revoke=True);self.assertEqual((await c.get(url)).status,401)
if __name__=="__main__":unittest.main()
