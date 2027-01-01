from types import SimpleNamespace
import unittest
from unittest.mock import patch
import sys
import employee_sales_scope as s
from utils.portal_policy import Role

class Scope(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        roles={"TU":Role.TERRITORY,"HR":Role.HR,"EMPLOYEE":Role.EMPLOYEE,"GUEST":Role.GUEST}
        self.patch=patch.dict(sys.modules,{"routes":SimpleNamespace(portal_session=SimpleNamespace(_staff_account=lambda u:bool(u)),portal_sales=SimpleNamespace(sales_allowed=lambda u:True)),
          "routes.portal_access":SimpleNamespace(role_for=lambda title,_:roles.get(title,Role.OTHER)),
          "utils.sales_directory":SimpleNamespace(is_sales_office=lambda name,key:key=="office" or name=="Офис")})
        self.patch.start()
        self.rows=[dict(key="a",name="A",active=True,territory_manager_id=1),dict(key="b",name="B",active=True,territory_manager_id=2),
          dict(key="closed",name="C",active=False,territory_manager_id=1),dict(key="office",name="Офис",active=True,territory_manager_id=1)]
        self.user=dict(user_id=1,is_super_admin=False,is_blocked=False,is_fired=False,permissions={"sales_access":True},position="TU")
    def tearDown(self):self.patch.stop()
    async def test_tu_only_own_territory_and_directory_fresh(self):
        self.assertEqual(s.resolve(self.user,self.rows,("a","b")),("a",))
        self.assertEqual(s.resolve(dict(self.user,position="HR"),self.rows,("a","b")),("a","b"))
        async def live():return self.rows
        reader=s.EmployeeSalesScope(live)
        first=await reader.current(self.user,("a","b"))
        self.rows[0]["territory_manager_id"]=2
        self.assertFalse(await reader.unchanged(self.user,self.user,("a","b"),first))
    async def test_no_title_only_and_no_blocked_guest_employee(self):
        for u in (dict(self.user,permissions={}),dict(self.user,is_blocked=True),dict(self.user,is_fired=True),dict(self.user,is_super_admin=True),dict(self.user,position="EMPLOYEE"),dict(self.user,position="GUEST")):
            self.assertEqual(s.resolve(u,self.rows,("a","b")),())
    async def test_roster_drift_and_duplicate_hold(self):
        with self.assertRaises(Exception):s.resolve(self.user,self.rows,("a",))
        with self.assertRaises(Exception):s.resolve(self.user,self.rows+[self.rows[0]],("a","b"))
if __name__=="__main__":unittest.main()
