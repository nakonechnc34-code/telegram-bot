from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, AsyncMock
from utils import vendor_local_preflight as p

class PreflightTests(unittest.TestCase):
    def test_explicit_run_id(self):
        uid="aaaa1111-2222-4333-8444-555555555555"
        self.assertIsNone(p.run_id({}))
        self.assertIsNone(p.run_id({"WOKKER_VENDOR_LOCAL_PREFLIGHT_ENABLED":"1","WOKKER_VENDOR_LOCAL_PREFLIGHT_RUN_ID":"x"}))
        self.assertEqual(p.run_id({"WOKKER_VENDOR_LOCAL_PREFLIGHT_ENABLED":"1","WOKKER_VENDOR_LOCAL_PREFLIGHT_RUN_ID":uid}),uid)
    def test_resource_guard(self):
        self.assertEqual(p.limit_for_browser(2*1024*p.MIB,255*p.MIB),int(2*1024*p.MIB*.70))
        self.assertIsNone(p.limit_for_browser(512*p.MIB,255*p.MIB))
        self.assertIsNone(p.limit_for_browser(1024*p.MIB,600*p.MIB))
        with TemporaryDirectory() as d:
            root=Path(d)
            (root/"memory.max").write_text(str(1024*p.MIB))
            (root/"memory.current").write_text(str(200*p.MIB))
            self.assertEqual(p.read_memory(root),(1024*p.MIB,200*p.MIB))
            (root/"memory.max").write_text("max")
            self.assertIsNone(p.read_memory(root))
    def test_marker_once_no_replay(self):
        with TemporaryDirectory() as d:
            root=Path(d)/"private"
            self.assertTrue(p.mark_once("test",root))
            self.assertFalse(p.mark_once("test",root))
    def test_fixed_child_diagnostics(self):
        from scripts.vendor_browser_preflight import browser_failure_code
        self.assertEqual(p.child_reason(0),"passed")
        self.assertEqual(p.child_reason(17),"sandbox_rejected")
        self.assertEqual(p.child_reason(-9),"unknown_child_exit")
        self.assertEqual(browser_failure_code(RuntimeError("No usable sandbox!")) ,17)
        self.assertEqual(browser_failure_code(RuntimeError("Cannot open display")),18)
        self.assertEqual(browser_failure_code(RuntimeError("error while loading shared libraries")),19)
        self.assertEqual(browser_failure_code(RuntimeError("unknown confidential detail")),20)

    def test_firefox_requires_full_sandbox(self):
        from scripts.vendor_browser_preflight import firefox_sandbox_ok, SANDBOX_FLAGS
        ok={k:"true" for k in SANDBOX_FLAGS}
        ok.update({"content-sandbox-level":"6","effective-content-sandbox-level":"6"})
        self.assertTrue(firefox_sandbox_ok(ok))
        for flag in SANDBOX_FLAGS:
            self.assertFalse(firefox_sandbox_ok({**ok,flag:"false"}))
        self.assertFalse(firefox_sandbox_ok({**ok,"effective-content-sandbox-level":"3"}))
        self.assertFalse(firefox_sandbox_ok({**ok,"content-sandbox-level":"0"}))
        self.assertFalse(firefox_sandbox_ok({**ok,"effective-content-sandbox-level":"unknown"}))
        self.assertFalse(firefox_sandbox_ok({}))
        self.assertEqual(p.child_reason(23),"firefox_sandbox_not_verified")
        self.assertEqual(p.child_reason(24),"firefox_diagnostics_navigation_failed")

    def test_kernel_isolation_requires_additional_filter_and_distinct_namespaces(self):
        from scripts.vendor_browser_preflight import real_content_isolated
        par={"Seccomp_filters":"1"}
        child={"Uid":"10001 10001 10001 10001","CapEff":"0000000000000000",
               "NoNewPrivs":"1","Seccomp":"2","Seccomp_filters":"2"}
        ns={"user":"user:[1]","mnt":"mnt:[2]"}
        childns={"user":"user:[3]","mnt":"mnt:[4]"}
        self.assertTrue(real_content_isolated(par,child,10001,ns,childns))
        self.assertFalse(real_content_isolated(par,{**child,"Seccomp_filters":"1"},10001,ns,childns))
        self.assertFalse(real_content_isolated(par,{**child,"NoNewPrivs":"0"},10001,ns,childns))
        self.assertFalse(real_content_isolated(par,{**child,"CapEff":"1"},10001,ns,childns))
        self.assertFalse(real_content_isolated(par,{**child,"Uid":"0 0 0 0"},10001,ns,childns))
        self.assertFalse(real_content_isolated(par,child,10001,ns,{**childns,"user":ns["user"]}))
        self.assertFalse(real_content_isolated(par,child,10001,ns,{**childns,"mnt":ns["mnt"]}))
        self.assertFalse(real_content_isolated(par,child,10001,ns,{}))

class BrowserProfileTests(unittest.IsolatedAsyncioTestCase):
    def test_only_executable_browser_and_display_tools_count(self):
        with TemporaryDirectory() as d:
            root=Path(d)
            firefox=root/"firefox-1"/"firefox"/"firefox"
            firefox.parent.mkdir(parents=True)
            firefox.write_text("test")
            with patch.object(p.shutil,"which",return_value="/test/tool"):
                self.assertFalse(p.browser_profile_present(root))
                firefox.chmod(0o755)
                self.assertTrue(p.browser_profile_present(root))
            with patch.object(p.shutil,"which",return_value=None):
                self.assertFalse(p.browser_profile_present(root))

    async def test_unavailable_profile_never_reserves_or_launches(self):
        with patch.object(p,"run_id",return_value="test"), \
             patch.object(p.asyncio,"sleep",new_callable=AsyncMock), \
             patch.object(p,"browser_profile_present",return_value=False), \
             patch.object(p,"consumed_marker",return_value=False), \
             patch.object(p,"mark_once") as mark, \
             patch.object(p.asyncio,"create_subprocess_exec",new_callable=AsyncMock) as spawn, \
             self.assertLogs(p.LOG,level="ERROR") as logs:
            await p.run()
            self.assertIn("browser_profile_required",logs.output[0])
            mark.assert_not_called()
            spawn.assert_not_awaited()

    async def test_consumed_run_not_repeated_in_lean_profile(self):
        with TemporaryDirectory() as d:
            root=Path(d)/"markers"
            self.assertFalse(p.consumed_marker("test",root))
            self.assertFalse(root.exists())
            self.assertTrue(p.mark_once("test",root))
            self.assertTrue(p.consumed_marker("test",root))
            before=(root/"test.started").read_bytes()
            with patch.object(p,"run_id",return_value="test"), \
                 patch.object(p.asyncio,"sleep",new_callable=AsyncMock), \
                 patch.object(p,"browser_profile_present",return_value=False), \
                 patch.object(p,"consumed_marker",return_value=True), \
                 patch.object(p,"mark_once") as mark, \
                 patch.object(p.asyncio,"create_subprocess_exec",new_callable=AsyncMock) as spawn, \
                 self.assertLogs(p.LOG,level="INFO") as logs:
                await p.run()
                self.assertIn("already_attempted_or_invalid_marker",logs.output[0])
                mark.assert_not_called()
                spawn.assert_not_awaited()
            self.assertEqual((root/"test.started").read_bytes(),before)

if __name__=="__main__":unittest.main()
