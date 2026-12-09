import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer

from routes.portal_documents import document_guard,document_module
from utils.portal_policy import Role


def test_unauthenticated_or_forbidden_deep_links_return_to_main():
    assert document_module("//unwanted.example/orders") is None
    assert document_module("/control/operational/")=="control"
    assert document_module("/orders.js") is None
    async def run():
        async def identity(request):
            return {"role":Role.EMPLOYEE} if request.headers.get("X-Test-Employee")=="1" else None
        async def html(_request):
            return web.Response(text="module")
        app=web.Application(middlewares=[document_guard(identity)])
        for path in ("/","/academy","/orders","/sales","/control/operational","/orders.js"):
            app.router.add_get(path,html)
        async with TestClient(TestServer(app)) as client:
            for path in ("/academy","/orders","/sales?next=https://foreign.example","/control/operational"):
                r=await client.get(path,allow_redirects=False)
                assert r.status==303 and r.headers["Location"]=="/"
                assert r.headers["Cache-Control"]=="no-store"
            for path,status in (("/orders",303),("/academy",200),("/sales",303)):
                r=await client.get(path,headers={"X-Test-Employee":"1"},allow_redirects=False)
                assert r.status==status
            assert (await client.get("/orders.js")).status==200
            assert (await client.get("/")).status==200
    asyncio.run(run())
