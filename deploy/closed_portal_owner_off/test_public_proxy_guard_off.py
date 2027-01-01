import asyncio
import os
from pathlib import Path
import tempfile
import unittest
from aiohttp import web, ClientSession, UnixConnector
from public_proxy_guard_off import middleware,HEADER

class Proxy(unittest.IsolatedAsyncioTestCase):
    async def test_real_unix_peer_and_native_header(self):
        uid=os.getuid()
        self.assertGreater(uid,0)
        async def handler(request):
            return web.json_response({"remote":request.remote,"forwarded":request.headers.get(HEADER)})
        with tempfile.TemporaryDirectory() as d:
            for expected,allowed in ((uid,True),(uid+1,False)):
                path=Path(d)/str(expected)
                app=web.Application(middlewares=[middleware(expected,global_max=1)])
                app.router.add_post("/api/portal/login",handler)
                app.router.add_post("/api/portal/mobile/login",handler)
                runner=web.AppRunner(app,access_log=None)
                await runner.setup()
                try:
                    await web.UnixSite(runner,str(path)).start()
                    async with ClientSession(connector=UnixConnector(path=str(path))) as c:
                        url="http://wokkeruser.ru/api/portal/login"
                        base={"Host":"wokkeruser.ru",HEADER:"203.0.113.8"}
                        async with c.post(url,headers=base) as r:
                            self.assertEqual(r.status,200 if allowed else 403)
                            if allowed:self.assertEqual(await r.json(),{"remote":"203.0.113.8","forwarded":None})
                        if allowed:
                            for extra in ({"X-Forwarded-For":"203.0.113.9"},{"X-Wokker-Scope":"everything"},{"Authorization":"Bearer fake"},{HEADER:"bad"}):
                                async with c.post(url,headers=base|extra) as r:self.assertEqual(r.status,400)
                            async with c.post(url,headers=base) as r:self.assertEqual(r.status,429)
                            async with c.post("http://wokkeruser.ru/api/portal/mobile/login",headers=base) as r:self.assertEqual(r.status,429)
                finally:await runner.cleanup()
if __name__=="__main__":unittest.main()
