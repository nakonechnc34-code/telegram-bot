from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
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

    def test_firefox_kernel_expected_boundaries(self):
        from scripts.vendor_browser_preflight import content_isolation_reason
        par={"Seccomp_filters":"1"}
        child={"Uid":"10001 10001 10001 10001","Gid":"10001 10001 10001 10001",
               "CapEff":"0","CapPrm":"0","CapInh":"0","CapAmb":"0",
               "NoNewPrivs":"1","Seccomp":"2","Seccomp_filters":"2"}
        ns={"user":"user:[1]","net":"net:[2]","ipc":"ipc:[3]","mnt":"mnt:[4]"}
        # Real Firefox need not create a mount namespace. All three native
        # namespaces must differ and the actual chroot/cwd must be proven.
        childns={"user":"user:[5]","net":"net:[6]","ipc":"ipc:[7]","mnt":"mnt:[4]"}
        root="/proc/123/fdinfo (deleted)"
        def reason(**overrides):
            args=dict(parent=par,child=child,uid=10001,gid=10001,parent_ns=ns,
                      child_ns=childns,root=root,cwd=root,threads=[child,child])
            return content_isolation_reason(**(args|overrides))
        self.assertEqual(reason(),0)
        for key,code in zip(("user","net","ipc"),(30,31,32)):
            self.assertEqual(reason(child_ns=childns|{key:ns[key]}),code)
        self.assertEqual(reason(child_ns={}),28)
        self.assertEqual(reason(child_ns=childns|{"user":"net:[99]"}),28)
        self.assertEqual(reason(root="/",cwd="/"),33)
        self.assertEqual(reason(root="/tmp/not-chroot",cwd="/tmp/not-chroot"),33)
        self.assertEqual(reason(root="/proc/123/fdinfo",cwd="/proc/123/fdinfo"),33)
        self.assertEqual(reason(cwd="/app"),33)
        self.assertEqual(reason(threads=[]),28)
        self.assertEqual(reason(child=child|{"Seccomp_filters":"1"}),34)
        self.assertEqual(reason(child=child|{"NoNewPrivs":"0"}),34)
        self.assertEqual(reason(child=child|{"Seccomp":"0"}),34)
        self.assertEqual(reason(child=child|{"Uid":"10001 10001 0 10001"}),35)
        self.assertEqual(reason(child=child|{"Gid":"10001 10001 0 10001"}),35)
        for cap in ("CapEff","CapPrm","CapInh","CapAmb"):
            self.assertEqual(reason(child=child|{cap:"1"}),35)
        # One unfiltered or privileged thread is also a refusal.
        self.assertEqual(reason(threads=[child,child|{"Seccomp_filters":"1"}]),34)
        self.assertEqual(reason(threads=[child,child|{"CapPrm":"1"}]),35)
        missing=child.copy()
        del missing["CapPrm"]
        self.assertEqual(reason(threads=[child,missing]),28)

    def test_pinned_firefox_exec_and_forkserver_process_titles(self):
        from scripts.vendor_browser_preflight import is_firefox_content, is_pinned_executable
        path=Path("/ms-playwright/firefox-1589/firefox/firefox")
        args=[str(path).encode(),b"-contentproc",b"-isForBrowser",b"123",b"tab"]
        direct=b"\0".join(args)+b"\0"
        forked=b" ".join(args)+b"\0"
        self.assertTrue(is_firefox_content(direct,path))
        self.assertTrue(is_firefox_content(forked,path))
        self.assertTrue(is_firefox_content(forked+b"\0.\0",path))
        self.assertFalse(is_firefox_content(forked.replace(b"123 tab",b"123 utility"),path))
        self.assertFalse(is_firefox_content(forked.replace(b"123 tab",b"123 tab utility"),path))
        self.assertFalse(is_firefox_content(forked.replace(b"123 tab",b"abc tab"),path))
        self.assertFalse(is_firefox_content(forked.replace(b"firefox-1589",b"firefox-1234"),path))
        self.assertFalse(is_firefox_content(forked.replace(b"-contentproc",b"-parent"),path))
        self.assertFalse(is_firefox_content(forked[:-3],path))
        self.assertFalse(is_firefox_content(b"",path))
        self.assertTrue(is_pinned_executable(str(path.resolve()),path))
        self.assertFalse(is_pinned_executable(str(path.resolve())+" (deleted)",path))
        self.assertFalse(is_pinned_executable("/usr/bin/firefox",path))

    def test_firefox_fixed_diagnostic_classes(self):
        expected={29:"firefox_content_process_not_found",
                  30:"firefox_user_namespace_not_isolated",
                  31:"firefox_network_namespace_not_isolated",
                  32:"firefox_ipc_namespace_not_isolated",
                  33:"firefox_chroot_not_verified",
                  34:"firefox_thread_filter_not_verified",
                  35:"firefox_content_credentials_not_verified",
                  36:"firefox_build_revision_not_verified",37:"firefox_content_executable_not_verified"}
        for rc,label in expected.items():self.assertEqual(p.child_reason(rc),label)

if __name__=="__main__":unittest.main()
