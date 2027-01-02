"""Synthetic only: exact panel overlay and immutable old history boundary."""
import hashlib,importlib.util,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).parent
def load(n):
    p=ROOT/n;spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
g=load("core_standing_coexist_owner_management_off.py")
h=load("core_combined_sales_persistent_panel_host_off.py")
class Panel(unittest.TestCase):
    def mount(self,dst,src=None,rw=False):return dict(type="bind",source=src or dst,destination=dst,rw=rw)
    def test_exact_primary_overlay_only(self):
        cid="1"*64;img="sha256:"+"2"*64
        old=[self.mount(k,rw=v) for k,v in g.GUEST_MOUNTS.items()]
        old.append(self.mount(g.EMERGENCY_RUNTIME,str(g.FULL_STATE/"public_employee_guest_composed_runtime.py")))
        new=old+[self.mount(k,v) for k,v in g.PANEL_MOUNTS.items()]
        with patch.object(g,"full_state_proof",return_value={"base_id":cid}),patch.object(g,"guest_employee_socket_proof",return_value={"legacy":True}) as p:
            self.assertEqual(g.full_primary_proof(new,img,cid)["primary"],{"legacy":True})
            self.assertEqual(len(p.call_args.args[0]),26)
            for bad in (old,new+[self.mount("/unexpected")],[dict(x,rw=True) if x["destination"]==g.PANEL_STATUS else x for x in new],[dict(x,source="/run") if x["destination"]==g.PANEL_SOURCE else x for x in new]):
                with self.assertRaises(ValueError):g.full_primary_proof(bad,img,cid)
            with self.assertRaises(ValueError):g.full_primary_proof(new,img,"3"*64)
    def test_guard_pin_and_history_unchanged(self):
        path=ROOT/"core_standing_coexist_owner_management_off.py"
        self.assertEqual(h.CODE_PINS["core_standing_coexist.py"],hashlib.sha256(path.read_bytes()).hexdigest())
        old=load("core_combined_sales_persistent_next_host_off.py")
        self.assertEqual({k:v for k,v in h.CODE_PINS.items() if k!="core_standing_coexist.py"},{k:v for k,v in old.CODE_PINS.items() if k!="core_standing_coexist.py"})
        self.assertEqual(h.TARGET,old.TARGET)
if __name__=="__main__":unittest.main()
