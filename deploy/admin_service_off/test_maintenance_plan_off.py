import unittest
from maintenance_plan_off import *
class Tests(unittest.TestCase):
    def setUp(self):
        self.key=b"x"*32;self.o=Owner(1,1,True,True,"a"*64)
        self.csrf=mac(self.key,"csrf-v1",{"session":self.o.native_session_digest,"owner":1})
        self.state=dict(module="sales",revision="b"*64,active=True,maintenance=False,verified_at=100)
        self.body=dict(module="sales",action="maintenance_on",revision="b"*64)
    def plan(self,**kwargs):
        return make_plan(kwargs.get("o",self.o),kwargs.get("origin",ORIGIN),self.key,kwargs.get("csrf",self.csrf),kwargs.get("body",self.body),kwargs.get("state",self.state),kwargs.get("now",100))
    def test_confirm_is_hold(self):
        p=self.plan();result=confirm_plan(self.o,ORIGIN,self.key,self.csrf,{**p,"confirmation":"1"},self.state,101)
        self.assertTrue(result["operator_required"]);self.assertFalse(result["executed"]);self.assertFalse(result["queue_created"])
    def test_wrong_owner_csrf_origin(self):
        for kwargs in ({"o":Owner(2,1,True,True,"a"*64)},{"origin":"https://other.invalid"},{"csrf":"0"*64}):
            with self.assertRaises(ValueError):self.plan(**kwargs)
    def test_recovery_core(self):
        for module in ("admin","core","portal"):
            with self.assertRaises(ValueError):self.plan(body={**self.body,"module":module},state={**self.state,"module":module})
    def test_stale_and_modified(self):
        p=self.plan()
        for state,when in ((self.state,191),({**self.state,"revision":"c"*64},101)):
            with self.assertRaises(ValueError):confirm_plan(self.o,ORIGIN,self.key,self.csrf,{**p,"confirmation":"1"},state,when)
        p["plan"]["action"]="restart"
        with self.assertRaises(ValueError):confirm_plan(self.o,ORIGIN,self.key,self.csrf,{**p,"confirmation":"1"},self.state,101)
    def test_entry_scoped(self):
        self.assertEqual(module_entry_state("sales",False,self.state),"DENY")
        self.assertEqual(module_entry_state("sales",True,None),"UNVERIFIED")
        self.assertEqual(module_entry_state("sales",True,{**self.state,"maintenance":True}),"TECHNICAL_WORKS")
        self.assertEqual(module_entry_state("sales",True,self.state),"NORMAL_ENTRY")
if __name__=="__main__":unittest.main()
