import asyncio,unittest,sys,types
from unittest.mock import patch
from types import SimpleNamespace
from psycopg2.extras import RealDictRow
from native_gateway import NativeMount,native_principal,Client
from legacy_reader import native_scope
from pathlib import Path
ROW=[dict(key="fixture",name="Fixture",active=True,territory_manager_id=1)]
def owner():
    return RealDictRow([("user_id",1),("is_super_admin",True),("is_blocked",False),("is_fired",False),("position","ТУ"),("permissions",{})])
async def directory():return ROW
class RealPrincipal(unittest.IsolatedAsyncioTestCase):
    async def test_native_realdictrow_owner_exact_scope(self):
        u=owner();self.assertIsNot(type(u),dict)
        with self.assertRaises(RuntimeError):native_scope(u,ROW)
        self.assertEqual(native_scope(native_principal(u),ROW).active,("fixture",))
        m=NativeMount(Client(Path("/fixture.sock"),b"x"*32,10008),directory)
        async def current(req):return u
        import routes
        central=types.ModuleType("routes.portal_session");central.get_portal_session_user=current;central._staff_account=lambda user:True
        sales=types.ModuleType("routes.portal_sales");sales.sales_allowed=lambda user:True
        # Isolated fixture for the existing server-owned session/permission
        # interfaces. Real psycopg2 row + actual native scope logic remains.
        with patch.dict(sys.modules,{"routes.portal_session":central,"routes.portal_sales":sales}),patch.object(routes,"portal_session",central,create=True),patch.object(routes,"portal_sales",sales,create=True):
            status,scope=await m.authorize(SimpleNamespace())
            self.assertEqual(status,0);self.assertEqual(scope.active,("fixture",))
            self.assertEqual(await m.workspace(u,"/sales",False),"/sales")
            sales.sales_allowed=lambda user:False
            self.assertEqual(await m.authorize(SimpleNamespace()),(403,None))
            self.assertIsNone(await m.workspace(u,"/sales",False))
    def test_strict_scope_unchanged(self):
        u=owner();u["is_blocked"]=True
        with self.assertRaises(RuntimeError):native_scope(native_principal(u),ROW)
        class Untrusted(dict):pass
        with self.assertRaises(RuntimeError):native_principal(Untrusted(u))
if __name__=="__main__":unittest.main()
