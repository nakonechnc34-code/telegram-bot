import asyncio
import unittest
from aiohttp import web
from employee_mobile_registry import ModuleRegistry,ReleasedSurface,ScopedProof,SURFACES,SCHEDULE_WEB,scope_pin
PIN="a"*64;RECEIPT="b"*64
OWNER=dict(user_id=1,position="Руководитель проекта",is_super_admin=True,is_fired=False,is_blocked=False)
TU=dict(OWNER,user_id=2,position="Территориальный управляющий",is_super_admin=False)
PRIOR={"sales":"/sales","control":"/control","time":"/timesheet"}
def release(key,surface,*,allow=True,actor=None,path=None):
    target=SURFACES[key,surface][0]
    async def gate(user):
        if not allow:return None
        return ScopedProof(user["user_id"] if actor is None else actor,scope_pin(("a","b")),target if path is None else path)
    return ReleasedSurface(key,surface,PIN,RECEIPT,gate)
def registry(*records,preview=False):
    routes=frozenset(v for r in records for v in SURFACES[r.module,r.surface][1])
    return ModuleRegistry(records,routes,routes,legacy_tabell_preview=preview)
class Registry(unittest.IsolatedAsyncioTestCase):
    async def test_current_sales_only_preserves_real_icon(self):
        r=registry(release("sales","desktop"),release("sales","mobile"),release("sales","native"))
        self.assertEqual(await r.web(TU,PRIOR,True),{"connected_modules":{"sales":"/sales"},"preview_modules":["sales"],"held_modules":[]})
        native=await r.native(TU,PRIOR,directory=False)
        self.assertEqual(native["modules"],["sales"]);self.assertEqual(native["home"]["tiles"],[]);self.assertEqual(native["home"]["preview_tiles"],[])
        self.assertFalse(native["home"]["directory"])
        self.assertEqual((await r.web(TU,{},True))["connected_modules"],{})
    async def test_old_control_surface_only_when_real_and_scoped(self):
        r=registry(release("control","mobile_read"),release("control","native"),release("control","desktop",allow=False))
        self.assertEqual((await r.web(TU,{},True))["control_mobile"],"/control/mobile")
        self.assertEqual((await r.web(TU,PRIOR,False))["connected_modules"],{})
        native=await r.native(TU,{},directory=True)
        self.assertEqual(native["modules"],["control"]);self.assertEqual(native["home"]["tiles"],["control"]);self.assertTrue(native["home"]["directory"])
        dual=registry(release("control","mobile_read"),release("control","mobile_execute"))
        self.assertNotIn("control",(await dual.web(TU,PRIOR,True))["connected_modules"])
    async def test_tabell_old_desktop_only_no_fake_native_grant(self):
        r=registry(release("time","desktop"))
        self.assertEqual((await r.web(OWNER,PRIOR,False))["connected_modules"],{"time":"/timesheet"})
        self.assertEqual((await r.web(OWNER,PRIOR,True))["held_modules"],[])
        self.assertEqual((await r.native(OWNER,PRIOR))["modules"],[])
        self.assertEqual((await r.native(OWNER,PRIOR))["home"]["preview_tiles"],[])
        legacy=registry(release("time","desktop"),preview=True)
        self.assertEqual((await legacy.native(OWNER,PRIOR))["home"]["preview_tiles"],["time"])
        self.assertEqual((await legacy.web(OWNER,PRIOR,True))["held_modules"],["time"])
        self.assertEqual((await legacy.native(OWNER,{}))["home"]["preview_tiles"],[])
    async def test_reject_stale_actor_wrong_route_and_role(self):
        r=registry(release("sales","mobile",actor=99),release("sales","native",path="https://attacker.invalid/"))
        self.assertEqual((await r.web(TU,PRIOR,True))["connected_modules"],{})
        self.assertEqual((await r.native(TU,PRIOR))["modules"],[])
        allowed=registry(release("sales","native"))
        for user in (dict(TU,is_fired=True),dict(TU,is_blocked=True),dict(TU,position="Тайный гость"),dict(TU,user_id=True)):
            self.assertEqual((await allowed.native(user,PRIOR,directory=True))["modules"],[])
    async def test_schedule_read_only_requires_old_grant_scope_and_route_set(self):
        prior={"schedule":"/schedule"}
        r=registry(release("schedule","desktop"))
        for user in (OWNER,TU):
            self.assertEqual((await r.web(user,prior,False))["connected_modules"],prior)
            # Old mobile personal and team views are independent of editor.
            self.assertEqual((await r.web(user,prior,True))["connected_modules"],{})
            self.assertEqual((await r.native(user,prior))["modules"],[])
        for user in (dict(TU,position="Повар горячего цеха"),dict(TU,position="Специалист по стандартам"),
                     dict(TU,is_fired=True),dict(TU,position="Тайный гость"),dict(TU,is_blocked=True)):
            self.assertEqual((await r.web(user,prior,False))["connected_modules"],{})
        self.assertEqual((await r.web(TU,{},False))["connected_modules"],{})
        self.assertEqual((await r.web(TU,{"schedule":"/portal-pilot/schedule"},False))["connected_modules"],{})
        for proof in (release("schedule","desktop",actor=999),release("schedule","desktop",allow=False),
                      release("schedule","desktop",path="/mobile/schedule")):
            self.assertEqual((await registry(proof).web(TU,prior,False))["connected_modules"],{})
    def test_schedule_exact_read_routes_and_no_unreleased_mobile_adapter(self):
        row=release("schedule","desktop")
        for missing in SCHEDULE_WEB:
            subset=SCHEDULE_WEB-{missing}
            with self.assertRaises(ValueError):ModuleRegistry((row,),SCHEDULE_WEB,subset)
            with self.assertRaises(ValueError):ModuleRegistry((row,),subset,SCHEDULE_WEB)
        r=ModuleRegistry((row,),SCHEDULE_WEB,SCHEDULE_WEB)
        with self.assertRaises(ValueError):r.validate_web_boundary({"/schedule"},{"/api/portal/schedule/day/save"})
        r.validate_web_boundary({"/schedule"},{p for m,p in SCHEDULE_WEB if m=="POST"})
        for surface in ("native","mobile","team","personal"):
            with self.assertRaises(ValueError):ModuleRegistry((ReleasedSurface("schedule",surface,PIN,RECEIPT,lambda _:True),),SCHEDULE_WEB,SCHEDULE_WEB)
        app=web.Application()
        async def handler(request):return web.Response()
        for method,path in SCHEDULE_WEB:app.router.add_route(method,path,handler)
        r.validate_registered(app)
        with self.assertRaises(ValueError):r.validate_registered(web.Application())
    def test_exact_caddy_and_mounted_routes_required(self):
        row=release("control","native");routes=SURFACES["control","native"][1]
        with self.assertRaises(ValueError):ModuleRegistry((row,),routes,frozenset())
        with self.assertRaises(ValueError):ModuleRegistry((row,),frozenset(),routes)
        with self.assertRaises(ValueError):ModuleRegistry((ReleasedSurface("time","native",PIN,RECEIPT,lambda _:True),),routes,routes)
        with self.assertRaises(ValueError):ModuleRegistry((ReleasedSurface("control","native","x",RECEIPT,lambda _:True),),routes,routes)
        r=ModuleRegistry((row,),routes,routes)
        app=web.Application()
        async def handler(request):return web.Response()
        for method,path in routes:app.router.add_route(method,path,handler)
        r.validate_registered(app)
        with self.assertRaises(ValueError):r.validate_registered(web.Application())
        web_r=registry(release("sales","mobile"))
        with self.assertRaises(ValueError):web_r.validate_web_boundary({"/sales"},set())
        web_r.validate_web_boundary({"/sales","/sales/mobile"},{"/api/portal/launch"})
if __name__=="__main__":unittest.main()
