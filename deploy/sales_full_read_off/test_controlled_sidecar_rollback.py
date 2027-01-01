import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import full_sales_web_sidecar_operator as o
class Rollback(unittest.TestCase):
    def simulate(self,changed):
        old=b"old-caddy";new=b"new-caddy";old_drop=b"emergency-drop";new_drop=b"v2-drop"
        state={"config":new if changed else old,"drop":new_drop,"primary":{"id":"primary"},"active":True}
        events=[]
        class Cmd:
            def command(self,args,**kw):
                events.append(tuple(args))
                if args[:2]==["systemctl","stop"] and args[-1]==self.SERVICE:state["primary"]=None
                if args[:2]==["systemctl","start"] and args[-1]==self.SERVICE:state["primary"]={"id":"emergency-restored"}
                return SimpleNamespace(returncode=0)
            SERVICE="wokker-employee-entry.service"
        b=Cmd()
        class Op:
            SERVICE="wokker-maintenance-public.service"
            def config(self):return state["config"],{}
            def replace_config(self,before,after,meta):
                self0=state["config"];assert self0==before;state["config"]=after;events.append(("replace-caddy",))
            def caddy_binary(self,pin):events.append(("verify-caddy",))
            def command(self,args,**kw):events.append(tuple(args));return b""
            def docker(self,*args,**kw):return None
            def inspect_container(self):return state["primary"]
        op=Op();st={"plan":{"caddy_binary_sha256":"a"*64}}
        class Android:
            def raw(self,path,mode):return state["drop"]
        android=Android()
        class UI:
            def replace_drop(self,before,after):
                assert state["drop"]==before;state["drop"]=after;events.append(("replace-drop",))
        ui=UI();r={"plan":{}};base=(None,None,None,r,b,st,op,None,None,None,None,None)
        guest=object();gq=aq={}
        def native(*a,**kw):return guest,gq,android,aq,ui,base,("BASELINE","PRIVATE_LOGIN")
        def profile(*a):self.assertIsNotNone(state["primary"]);events.append(("emergency-profile",));return "primary"
        g=SimpleNamespace(native_state=native,base_profile=profile,primary_args=lambda *a:["emergency"],DROP=Path("/fixture/drop"),DROP_BODY=old_drop)
        guard=SimpleNamespace(native_state=native,exact_primary_args=lambda *a:["emergency"] if not changed else ["new"],DROP_BODY=new_drop)
        with tempfile.TemporaryDirectory() as t:
            with patch.object(o,"SIDE_UNIT",Path(t)/"side.service"),patch.object(o,"WORK_UNIT",Path(t)/"work.service"),patch.object(o,"module",return_value=object()),patch.object(o,"worker_status",return_value=(None,None,"worker-same")),patch.object(o,"raw",return_value=json.dumps({"plan":{"worker_container_id":"worker-same"}}).encode()):
                o.rollback(base,guard,g,old,new)
        self.assertEqual(state["config"],old);self.assertEqual(state["drop"],old_drop);self.assertIsNotNone(state["primary"])
        self.assertIn(("emergency-profile",),events)
        return events
    def test_pre_caddy_failure_keeps_primary(self):
        e=self.simulate(False)
        self.assertNotIn(("systemctl","stop","wokker-employee-entry.service"),e)
        self.assertNotIn(("systemctl","start","wokker-employee-entry.service"),e)
        self.assertNotIn(("systemctl","restart","wokker-maintenance-public.service"),e)
    def test_after_caddy_failure_restore_emergency_before_restart(self):
        e=self.simulate(True)
        self.assertLess(e.index(("replace-caddy",)),e.index(("systemctl","stop","wokker-employee-entry.service")))
        self.assertLess(e.index(("systemctl","stop","wokker-employee-entry.service")),e.index(("replace-drop",)))
        self.assertLess(e.index(("replace-drop",)),e.index(("systemctl","restart","wokker-maintenance-public.service")))
        self.assertLess(e.index(("systemctl","restart","wokker-maintenance-public.service")),e.index(("systemctl","start","wokker-employee-entry.service")))
if __name__=="__main__":unittest.main()
