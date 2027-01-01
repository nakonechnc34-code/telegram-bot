from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import unittest
import symtable
import contextlib
import io
import employee_guest_held_overlay as o
ROOT=Path(__file__).resolve().parents[2]
class Operator(unittest.TestCase):
    def setUp(self):
        self.op=SimpleNamespace(NAME="wokker-employee-public-browser",HTTP=Path("/run/wokker-employee-public/portal.sock"))
        self.base=["docker","run","--name",self.op.NAME,"--network","none","--read-only",
          "-v","/old/android.py:/run/public_employee_android_runtime.py:ro","-v","/old/mount.py:/app/deploy/closed_portal_owner_off/android_existing_native_mount.py:ro",
          "-v","/old/desktop.js:/app/frontend/portal-pilot.js:ro","-v","/old/mobile.js:/app/frontend/portal-mobile.js:ro",
          "-v","/run/android:/run/wokker-android-receipt:ro","-v","/run/wokker-employee-public:/run/wokker-employee-public:rw",
          "--entrypoint","python","image","-I","-B","/run/public_employee_android_runtime.py","--receipt","/old/auth.json","--sales-receipt","/old/sales.json","--ui-receipt","/old/ui.json","--android-receipt","/old/android.json"]
        self.a=SimpleNamespace(args_android=lambda *x:list(self.base))
    def test_runtime_main_uses_global_asset_pins(self):
        path=ROOT/'deploy/closed_portal_owner_off/public_employee_guest_held_runtime.py'
        symbols=symtable.symtable(path.read_text(),str(path),'exec')
        main=next(s for s in symbols.get_children() if s.get_name()=='main')
        self.assertTrue(main.lookup('ASSETS').is_global())
        self.assertFalse(main.lookup('ASSETS').is_local())
    def test_precheck_trace_only_fixed_exception_shape(self):
        child=SimpleNamespace(stdout=True,communicate=lambda **kw:(b'private text token\nHOLD_GUEST_HELD_WEB_ASSETS_PRECHECK UnboundLocalError runtime.py:48\nHOLD_GUEST_HELD_WEB_ASSETS_PRECHECK invalid secret text\n',None))
        out=io.StringIO()
        with contextlib.redirect_stdout(out):o.precheck_trace(child)
        self.assertEqual(out.getvalue(),'HOLD_GUEST_HELD_WEB_ASSETS_PRECHECK UnboundLocalError runtime.py:48\n')
    def test_exact_pins(self):
        for n,h in o.SOURCES.items():
            path=(ROOT/"frontend"/n) if n.endswith(".js") else (ROOT/"deploy/closed_portal_owner_off"/n)
            self.assertEqual(o.sha(path.read_bytes()),h)
    def test_preserve_android_and_replace_only_reviewed_assets_trace(self):
        a=o.args_guest(self.a,None,None,self.op,{})
        self.assertIn("/old/android.py:/run/public_employee_android_runtime.py:ro",a)
        self.assertIn("/run/android:/run/wokker-android-receipt:ro",a)
        self.assertNotIn("/old/mount.py:/app/deploy/closed_portal_owner_off/android_existing_native_mount.py:ro",a)
        self.assertIn(str(o.STATE/"android_existing_native_mount.py")+":/app/deploy/closed_portal_owner_off/android_existing_native_mount.py:ro",a)
        self.assertIn(str(o.STATE/"portal-pilot.js")+":/app/frontend/portal-pilot.js:ro",a)
        self.assertIn(str(o.STATE/"portal-mobile.js")+":/app/frontend/portal-mobile.js:ro",a)
        self.assertEqual(a[a.index("--network")+1],"none")
        self.assertIn("/run/public_employee_guest_held_runtime.py",a)
        self.assertNotIn("/run/public_employee_android_runtime.py",a)
    def test_shadow_separate_readonly_receipt(self):
        a=o.args_guest(self.a,None,None,self.op,{},True)
        self.assertEqual(a[a.index("--name")+1],o.SHADOW_NAME);self.assertEqual(a[-1],"--shadow-http")
        self.assertIn(str(o.SHADOW_RUN)+":/run/wokker-guest-assets-receipt:ro",a)
        self.assertIn(str(o.SHADOW_HTTP.parent)+":"+str(o.SHADOW_HTTP.parent)+":rw",a)
        self.assertNotIn("/run/wokker-employee-public:/run/wokker-employee-public:rw",a)
    def test_rollback_no_caddy_restart(self):
        events=[];drop=[o.DROP_BODY]
        op=SimpleNamespace(inspect_container=lambda:None)
        v=SimpleNamespace(RUN=Path("/tmp/nonexistent-guestheld"),cleanup=lambda *a:events.append("cleanup"))
        b=SimpleNamespace(SERVICE="portal",command=lambda args,**kw:(events.append(tuple(args)) or SimpleNamespace(returncode=0)))
        u=SimpleNamespace(remove_ui=lambda *a:events.append("remove_ui"),replace_drop=lambda old,new:(events.append("restore_drop"),drop.__setitem__(0,new)))
        a=SimpleNamespace(DROP_BODY=b"old-android-drop",raw=lambda *a:drop[0],remove_receipt=lambda *a:events.append("remove_android"),get_state=lambda *a,**kw:({},None,None,u,base),profile=lambda *a:events.append("old_android_profile"))
        base=({},None,v,{},b,{},op,None,None,{"local_config_id":"fixture"},None,None)
        with patch.object(o,"get_state",return_value=({},a,{},u,base)),patch.object(o,"remove_receipt",side_effect=lambda *a:events.append("remove_guest")),patch.object(o.time,"sleep"),patch.object(Path,"is_file",return_value=True):
            o.restore()
        self.assertLess(events.index(("systemctl","stop","portal")),events.index("restore_drop"))
        self.assertLess(events.index("restore_drop"),events.index(("systemctl","start","portal")))
        self.assertTrue(all(not(type(x)is tuple and "restart" in x) for x in events))
        self.assertEqual(events[-1],"old_android_profile")
if __name__=="__main__":unittest.main()
