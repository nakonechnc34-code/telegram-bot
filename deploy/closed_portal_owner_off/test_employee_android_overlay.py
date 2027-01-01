"""Pure operator contract/rollback tests. No real host, Docker, provider, DB."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import unittest
import employee_android_overlay as o

ROOT=Path(__file__).resolve().parents[2]
class Operator(unittest.TestCase):
    def setUp(self):
        self.old=(ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-sales-pilot").read_bytes()
        self.new=(ROOT/"deploy/wokker-maintenance-off/Caddyfile.employee-android-pilot").read_bytes()
        self.op=SimpleNamespace(NAME="wokker-employee-public",HTTP=Path("/run/wokker-employee-public/portal.sock"),SERVICE="wokker-maintenance.service")
        self.baseargs=["/usr/bin/docker","--host","unix:///var/run/docker.sock","run","--rm","--name",self.op.NAME,"--network","none","--read-only","--cap-drop","ALL","--user","19002:19002",
          "-v","/old/ui.py:/run/public_employee_sales_ui_runtime.py:ro","-v","/run/old-ui:/run/wokker-sales-ui-receipt:ro","-v","/run/wokker-employee-public:/run/wokker-employee-public:rw",
          "--entrypoint","python","sha256:fixture","-I","-B","/run/public_employee_sales_ui_runtime.py","--receipt","/run/old/auth.json","--sales-receipt","/run/old/sales.json","--ui-receipt","/run/old-ui/ui.json"]
        self.u=SimpleNamespace(args_ui=lambda *args:list(self.baseargs))
    def test_exact_caddy_two_paths_only(self):
        o.native_caddy(self.old,self.new)
        for bad in (self.new.replace(b"/api/wokker/native/v1/workspace",b"/api/wokker/native/v1/*"),
                    self.new.replace(b"header_up -Forwarded",b"header_up Forwarded evil")):
            with self.assertRaises(Exception):o.native_caddy(self.old,bad)
    def test_mount_existing_receipts_and_new_executable(self):
        a=o.args_android(self.u,None,self.op,{})
        self.assertIn("/old/ui.py:/run/public_employee_sales_ui_runtime.py:ro",a)
        self.assertIn("/run/old-ui:/run/wokker-sales-ui-receipt:ro",a)
        self.assertNotIn("/run/public_employee_sales_ui_runtime.py",a)
        self.assertIn("/run/public_employee_android_runtime.py",a)
        self.assertEqual(a[a.index("--name")+1],self.op.NAME)
        self.assertEqual(a[a.index("--network")+1],"none")
        self.assertTrue(all(x.endswith(":ro") for i,x in enumerate(a) if i and a[i-1]=="-v" and "android" in x))
        self.assertIn("/run/public_employee_sales_ui_runtime.py",self.baseargs)
    def test_shadow_only_own_socket_and_receipt(self):
        a=o.args_android(self.u,None,self.op,{},True)
        self.assertEqual(a[a.index("--name")+1],o.SHADOW_NAME)
        self.assertEqual(a[-1],"--shadow-http")
        self.assertNotIn("/run/wokker-employee-public:/run/wokker-employee-public:rw",a)
        self.assertIn(str(o.SHADOW_HTTP.parent)+":"+str(o.SHADOW_HTTP.parent)+":rw",a)
        self.assertIn(str(o.SHADOW_RUN)+":/run/wokker-android-receipt:ro",a)
    def test_container_profile_exact_rejects_network_and_mount(self):
        a=o.args_android(self.u,None,self.op,{})
        c={"State":{"Running":True},"Image":"sha256:fixture","Name":"/"+self.op.NAME,"Id":"fixture",
           "Config":{"Cmd":a[a.index("--entrypoint")+3:],"Entrypoint":["python"],"User":"19002:19002"},
           "HostConfig":{"NetworkMode":"none","ReadonlyRootfs":True,"CapDrop":["ALL"],"PortBindings":None,"Memory":512*1024*1024,"PidsLimit":64},
           "Mounts":[dict(Source=x.split(":")[0],Destination=x.split(":")[1],RW=x.endswith(":rw"),Type="bind") for i,x in enumerate(a) if i and a[i-1]=="-v"]}
        self.assertEqual(o.verify_container(c,a,"sha256:fixture"),"fixture")
        c["HostConfig"]["NetworkMode"]="host"
        with self.assertRaises(Exception):o.verify_container(c,a,"sha256:fixture")
        c["HostConfig"]["NetworkMode"]="none";c["Mounts"].append(dict(Source="/evil",Destination="/evil",RW=True,Type="bind"))
        with self.assertRaises(Exception):o.verify_container(c,a,"sha256:fixture")
    def test_caddy_restart_fresh_proxy_identity(self):
        events=[];self.op.config=lambda:(self.old,"meta")
        self.op.replace_config=lambda before,after,meta:events.append(("replace",before,after,meta))
        self.op.caddy_binary=lambda x:events.append(("binary",x))
        self.op.command=lambda args,**kw:events.append(tuple(args))
        with patch.object(o,"peer",side_effect=lambda *a:events.append("fresh_uid")):
            o.switch_caddy(self.op,{"plan":{"caddy_binary_sha256":"pin"}},self.old,self.new)
        self.assertEqual([x[0] if type(x)is tuple else x for x in events],["replace","binary","systemctl","fresh_uid"])
    def test_rollback_stops_new_before_caddy_old_then_old_service(self):
        events=[];cfg=[self.new];drop=[o.DROP_BODY]
        self.op.config=lambda:(cfg[0],None);self.op.inspect_container=lambda:None
        self.op.probe=lambda path:(404,b"")
        self.op.caddy_binary=lambda *_:None
        v=SimpleNamespace(RUN=Path("/tmp/nonexistent-android-test"),cleanup=lambda *a:events.append("cleanup"),raw=lambda *a:b"")
        def command(args,**kw):
            events.append(tuple(args))
            return SimpleNamespace(returncode=0)
        b=SimpleNamespace(command=command,SERVICE="portal")
        u=SimpleNamespace(DROP=b"old-drop",remove_ui=lambda *_:events.append("remove_ui"),
            replace_drop=lambda old,new:(events.append("restore_drop"),drop.__setitem__(0,new)),profile=lambda *a:events.append("old_profile"))
        prev={};base=(prev,None,v,{},b,{},self.op,None,None,{"local_config_id":"fixture"},None,None)
        q={"plan_pin":"plan"};files={"Caddyfile.employee-android-pilot":self.new}
        def switch(op,st,before,after):
            self.assertEqual((before,after),(self.new,self.old));events.append("restore_caddy");cfg[0]=after
        with patch.object(o,"get_state",return_value=(q,files,self.old,u,base)),patch.object(o,"raw",side_effect=lambda *a:drop[0]),patch.object(o,"switch_caddy",side_effect=switch),patch.object(o,"remove_receipt",side_effect=lambda *a:events.append("remove_android")),patch.object(o,"base_state",return_value=base),patch.object(o.time,"sleep"),patch.object(Path,"is_file",return_value=True):
            o.restore()
        self.assertLess(events.index(("systemctl","stop","portal")),events.index("restore_caddy"))
        self.assertLess(events.index("restore_caddy"),events.index("restore_drop"))
        self.assertLess(events.index("restore_drop"),events.index(("systemctl","start","portal")))
        self.assertEqual(events[-1],"old_profile")
if __name__=="__main__":unittest.main()
