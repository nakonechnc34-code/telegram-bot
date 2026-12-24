"""Only loopback synthetic API/WebSocket. No production service or credentials."""
import asyncio
import base64
import ssl
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path

from aiohttp import ClientSession, WSServerHandshakeError, web
from scripts.vendor_inner_tls_host_fixture import generate_values, generate, read_private
from utils import vendor_inner_tls_probe as p


class GateTests(unittest.TestCase):
    def test_explicit_canonical_short_window(self):
        now=datetime.now(timezone.utc).replace(microsecond=0)
        env,_=generate_values(now)
        self.assertIsNone(p.armed_gate({},now))
        self.assertIsNotNone(p.armed_gate(env,now))
        self.assertIsNone(p.armed_gate(env,now-timedelta(seconds=1)))
        self.assertIsNone(p.armed_gate(env,now+timedelta(minutes=10)))
        self.assertIsNone(p.armed_gate(dict(env,**{p.PREFIX+"RUN_ID":"bad"}),now))
        self.assertIsNone(p.armed_gate(dict(env,**{p.PREFIX+"UNTIL":(now+timedelta(minutes=11)).strftime("%Y-%m-%dT%H:%M:%SZ")}),now))

    def test_generate_settings_private_and_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            child=Path(directory)/"probe"
            generate(child)
            settings=read_private(child/"client-settings.private.json")
            self.assertEqual(len(settings),4)
            self.assertIn(p.PREFIX+"CLIENT_KEY_PEM_B64",settings)
            self.assertNotIn(p.PREFIX+"SERVER_KEY_PEM_B64",settings)
            self.assertEqual((child/"server-settings.private.json").stat().st_mode&0o777,0o600)
            self.assertEqual((child/"client-settings.private.json").stat().st_mode&0o777,0o600)

    def test_canonical_bounded_pem_no_echo(self):
        env,_=generate_values()
        good=env[p.PREFIX+"SERVER_KEY_PEM_B64"]
        self.assertIn("-----BEGIN PRIVATE KEY-----",p.pem(env,"SERVER_KEY_PEM","PRIVATE KEY"))
        for value in (good+"\n",good+"=", "!"*4, "A"*21849,
                      base64.b64encode(b"x"*16385).decode(),
                      base64.b64encode(b"-----BEGIN CERTIFICATE-----\nYWJj\n-----END CERTIFICATE-----").decode(),
                      base64.b64encode(b"-----BEGIN PRIVATE KEY-----\nabc!\n-----END PRIVATE KEY-----").decode()):
            with self.assertRaisesRegex(p.Reject,"^config$"):
                p.pem(dict(env,**{p.PREFIX+"SERVER_KEY_PEM_B64":value}),"SERVER_KEY_PEM","PRIVATE KEY")

    def test_atomic_private_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            marker=Path(directory)/"marker"
            ident="aaaa1111-2222-4333-8444-555555555555"
            self.assertFalse(p.claim_once("bad",marker))
            self.assertTrue(p.claim_once(ident,marker))
            self.assertFalse(p.claim_once(ident,marker))
            self.assertEqual((marker/(ident+".used")).read_text(),"synthetic one-shot\n")
            marker.chmod(0o755)
            self.assertFalse(p.claim_once("aaaa1111-2222-4333-8444-555555555556",marker))


class HostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.markers=Path(self.temp.name)/"markers"
        self.now=datetime.now(timezone.utc).replace(microsecond=0)
        self.env,self.client=generate_values(self.now)
        self.handler=p.Handler(marker_root=self.markers,env=self.env,now=lambda:self.now)
        async def route(req):
            return await self.handler(req)
        app=web.Application()
        app.router.add_get(p.PATH,route,allow_head=False)
        self.runner=web.AppRunner(app,access_log=None)
        await self.runner.setup()
        site=web.TCPSite(self.runner,"127.0.0.1",0)
        await site.start()
        self.url=f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"+p.PATH
        self.session=ClientSession()

    async def asyncTearDown(self):
        await self.session.close()
        await self.runner.cleanup()

    async def connect(self,**kwargs):
        return await self.session.ws_connect(self.url,protocols=(p.SUBPROTOCOL,),
            headers={"Host":p.HOST},max_msg_size=p.FRAME,compress=0,**kwargs)

    async def transaction(self,settings=None,heartbeat=None,hostname=p.HOST):
        ws=await self.connect()
        async with ws:
            ctx,pin=p.context_client(self.client if settings is None else settings)
            channel=p.InnerTLS(ws,ctx,server=False,hostname=hostname)
            await channel.handshake(pin)
            challenge=await channel.read_message()
            self.assertTrue(p.CHALLENGE_RE.fullmatch(challenge))
            await channel.send_message(heartbeat or b"WOKKER_PROBE_V1:"+challenge)
            return await channel.read_message(),challenge

    async def test_daily_route_disabled_or_wrong_http_headers(self):
        self.env[p.PREFIX+"ENABLED"]="0"
        async with self.session.get(self.url,headers={"Host":p.HOST}) as reply:
            self.assertEqual(reply.status,404)
        self.assertFalse(self.markers.exists())
        self.env[p.PREFIX+"ENABLED"]="1"
        for headers in ({"Host":"wrong.invalid"},{"Host":p.HOST,"Origin":"https://wokkeruser.ru"},
                        {"Host":p.HOST,"Cookie":"x=y"},{"Host":p.HOST,"Authorization":"synthetic"}):
            async with self.session.get(self.url,headers=headers) as reply:
                self.assertEqual(reply.status,403)
        async with self.session.get(self.url+"?x=1",headers={"Host":p.HOST}) as reply:
            self.assertEqual(reply.status,403)
        self.assertEqual(self.handler.attempts,0)

    async def test_correct_mutual_auth_works_through_plain_outer_and_is_one_shot(self):
        reply,challenge=await self.transaction()
        self.assertEqual(reply,b"WOKKER_PROBE_OK:"+challenge)
        self.assertTrue(self.handler.used)
        self.assertEqual(len(list(self.markers.iterdir())),1)
        with self.assertRaises(WSServerHandshakeError) as err:
            await self.connect()
        self.assertEqual(err.exception.status,404)
        # Process restart: same run ID cannot produce a second heartbeat.
        self.handler=p.Handler(marker_root=self.markers,env=self.env,now=lambda:self.now)
        with self.assertRaises(p.Reject):
            await self.transaction()
        self.assertEqual(len(list(self.markers.iterdir())),1)

    async def test_wrong_client_certificate_and_hostname_never_claim(self):
        _,other=generate_values(self.now)
        # Trust the real server, but offer a different unrelated client CA.
        wrong=dict(other,**{p.PREFIX+"SERVER_CA_PEM_B64":self.client[p.PREFIX+"SERVER_CA_PEM_B64"],
                          p.PREFIX+"SERVER_PIN":self.client[p.PREFIX+"SERVER_PIN"]})
        with self.assertRaises(p.Reject):
            await self.transaction(wrong)
        self.assertFalse(self.markers.exists())
        self.handler.last_attempt=-1e30
        with self.assertRaises(p.Reject):
            await self.transaction(hostname="wrong.invalid")
        self.assertFalse(self.markers.exists())
        self.handler.last_attempt=-1e30
        # A certificate from the correct CA still needs the exact cert pin.
        self.handler.context=None
        self.env[p.PREFIX+"CLIENT_PIN"]="0"*64
        with self.assertRaises(p.Reject):
            await self.transaction()
        self.assertFalse(self.markers.exists())

    async def test_missing_client_certificate_and_forged_forwarded_tls(self):
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version=ctx.maximum_version=ssl.TLSVersion.TLSv1_3
        ctx.load_verify_locations(cadata=p.pem(self.client,"SERVER_CA_PEM","CERTIFICATE"))
        async with self.session.ws_connect(self.url,protocols=(p.SUBPROTOCOL,),headers={"Host":p.HOST,"X-Forwarded-Proto":"https"},max_msg_size=p.FRAME,compress=0) as ws:
            channel=p.InnerTLS(ws,ctx,server=False,hostname=p.HOST)
            with self.assertRaises(p.Reject):
                await channel.handshake(self.client[p.PREFIX+"SERVER_PIN"])
                await channel.read_message()
        self.assertFalse(self.markers.exists())

    async def test_wrong_heartbeat_consumes_authenticated_one_shot_but_no_ack(self):
        with self.assertRaises(p.Reject):
            await self.transaction(heartbeat=b"not-the-fixed-heartbeat")
        self.assertTrue(self.handler.used)
        self.assertEqual(len(list(self.markers.iterdir())),1)

    async def test_concurrency_attempt_cap_and_text_frame_rejected(self):
        ws=await self.connect()
        async with ws:
            with self.assertRaises(WSServerHandshakeError) as error:
                await self.connect()
            self.assertEqual(error.exception.status,429)
            await ws.send_str("not TLS")
            await asyncio.wait_for(ws.receive(),2)
        self.assertFalse(self.markers.exists())
        self.handler.attempts=p.HANDSHAKE_LIMIT
        with self.assertRaises(WSServerHandshakeError) as error:
            await self.connect()
        self.assertEqual(error.exception.status,429)

    async def test_idle_deadline_without_claim(self):
        ws=await self.connect()
        async with ws:
            reply=await asyncio.wait_for(ws.receive(),p.TIMEOUT+2)
            self.assertNotEqual(reply.type,p.WSMsgType.BINARY)
        self.assertFalse(self.markers.exists())

    async def test_bad_config_does_not_open_websocket(self):
        for value in ("not a key","A"*21849,base64.b64encode(b"-----BEGIN PRIVATE KEY-----\nYWJj\n-----END PRIVATE KEY-----").decode()):
            self.handler.last_attempt=-1e30
            self.env[p.PREFIX+"SERVER_KEY_PEM_B64"]=value
            with self.assertRaises(WSServerHandshakeError) as error:
                await self.connect()
            self.assertEqual(error.exception.status,404)
            self.assertFalse(self.markers.exists())
