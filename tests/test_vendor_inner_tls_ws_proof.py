"""Offline synthetic inner TLS over WebSocket; never imported by the application."""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import secrets
import ssl
import struct
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiohttp import ClientConnectionError, ClientSession, TCPConnector, WSMsgType, web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

INNER_HOST = "vendor-fixture.invalid"
AUTH = "synthetic-bearer-0577d50cff9f"
PAYLOAD = "synthetic-guest-text-eeae3c8c0c6a"
FRAME = 16384
TOTAL = 65536
MAX_FRAMES = 64
MESSAGE = 4096
TIMEOUT = 4.0


class Reject(Exception):
    pass


class InnerTLS:
    """Bounded, single-request fixture; OpenSSL owns all TLS cryptography."""
    def __init__(self, ws, context, *, server, hostname=None, timeout=TIMEOUT):
        self.ws = ws
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = context.wrap_bio(self.incoming, self.outgoing,
            server_side=server, server_hostname=None if server else hostname)
        self.server = server
        self.deadline = asyncio.get_running_loop().time() + timeout
        self.transferred = 0
        self.frames = 0
        self.authenticated = False

    def remaining(self):
        time_left = self.deadline - asyncio.get_running_loop().time()
        if time_left <= 0:
            raise Reject("timeout")
        return time_left

    def account(self, packet):
        if not isinstance(packet, bytes) or not 1 <= len(packet) <= FRAME:
            raise Reject("frame")
        self.transferred += len(packet)
        self.frames += 1
        if self.transferred > TOTAL or self.frames > MAX_FRAMES:
            raise Reject("budget")

    async def flush(self):
        while self.outgoing.pending:
            packet = self.outgoing.read(FRAME)
            self.account(packet)
            remaining = self.remaining()
            await asyncio.wait_for(self.ws.send_bytes(packet), remaining)

    async def receive(self):
        remaining = self.remaining()
        packet = await asyncio.wait_for(self.ws.receive(), remaining)
        if packet.type is not WSMsgType.BINARY:
            raise Reject("protocol")
        self.account(packet.data)
        self.incoming.write(packet.data)

    async def invoke(self, action):
        try:
            while True:
                self.remaining()
                try:
                    value = action()
                except ssl.SSLWantReadError:
                    await self.flush()
                    await self.receive()
                except ssl.SSLWantWriteError:
                    if not self.outgoing.pending:
                        raise Reject("protocol")
                    await self.flush()
                else:
                    await self.flush()
                    return value
        except (ssl.SSLError, OSError, ClientConnectionError, asyncio.TimeoutError):
            raise Reject("tls_or_timeout") from None

    async def handshake(self, pinned_peer):
        await self.invoke(self.tls.do_handshake)
        der = self.tls.getpeercert(binary_form=True)
        if (self.tls.version() != "TLSv1.3"
                or self.tls.context.verify_mode != ssl.CERT_REQUIRED
                or not der
                or not hmac.compare_digest(hashlib.sha256(der).hexdigest(), pinned_peer)):
            raise Reject("identity")
        self.authenticated = True

    async def read_exact(self, n):
        out = bytearray()
        while len(out) < n:
            portion = await self.invoke(lambda: self.tls.read(n-len(out)))
            if not portion:
                raise Reject("eof")
            out.extend(portion)
        return bytes(out)

    async def read_message(self):
        if not self.authenticated:
            raise Reject("identity")
        n = struct.unpack("!I", await self.read_exact(4))[0]
        if not 1 <= n <= MESSAGE:
            raise Reject("message")
        return await self.read_exact(n)

    async def send_message(self, body):
        if not self.authenticated:
            raise Reject("identity")
        if not isinstance(body, bytes) or not 1 <= len(body) <= MESSAGE:
            raise Reject("message")
        await self.raw_write(struct.pack("!I", len(body)) + body)

    async def raw_write(self, body):
        offset = 0
        while offset < len(body):
            consumed = await self.invoke(lambda: self.tls.write(body[offset:]))
            if consumed <= 0:
                raise Reject("eof")
            offset += consumed


def cert_pair(root, label, issuer=None, host=None, client=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name)
        .issuer_name(name if issuer is None else issuer[0].subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1))
        .not_valid_after(now+timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=issuer is None,
                    path_length=0 if issuer is None else None), critical=True))
    if issuer is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage([
            ExtendedKeyUsageOID.CLIENT_AUTH if client else ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        if host is not None:
            san = x509.IPAddress(ipaddress.ip_address(host)) if host == "127.0.0.1" else x509.DNSName(host)
            builder = builder.add_extension(x509.SubjectAlternativeName([san]), critical=False)
    cert = builder.sign(key if issuer is None else issuer[1], hashes.SHA256())
    certfile, keyfile = root/(label+".pem"), root/(label+".key")
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    keyfile.chmod(0o600)
    return cert, key, str(certfile), str(keyfile)


def fingerprint(pair):
    return hashlib.sha256(pair[0].public_bytes(serialization.Encoding.DER)).hexdigest()


def inner_server_context(pair, ca):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.options |= ssl.OP_NO_TICKET
    ctx.num_tickets = 0
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=ca[2])
    ctx.load_cert_chain(pair[2],pair[3])
    return ctx


def inner_client_context(pair, ca):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.options |= ssl.OP_NO_TICKET
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = True
    ctx.load_verify_locations(cafile=ca[2])
    if pair:
        ctx.load_cert_chain(pair[2],pair[3])
    return ctx


class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.server_ca = cert_pair(root, "inner-server-ca")
        self.client_ca = cert_pair(root, "inner-client-ca")
        self.bad_ca = cert_pair(root, "bad-ca")
        self.outer_ca = cert_pair(root, "outer-ca")
        self.inner_server = cert_pair(root, "inner-server", self.server_ca, host=INNER_HOST)
        self.inner_client = cert_pair(root, "inner-client", self.client_ca, client=True)
        self.other_client = cert_pair(root, "other-client", self.client_ca, client=True)
        self.bad_client = cert_pair(root, "bad-client", self.bad_ca, client=True)
        outer_cert = cert_pair(root, "outer-server", self.outer_ca, host="127.0.0.1")
        self.outer_client_ctx = ssl.create_default_context(cafile=self.outer_ca[2])
        outer_server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        outer_server_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        outer_server_ctx.load_cert_chain(outer_cert[2],outer_cert[3])
        self.inner_server_ctx = inner_server_context(self.inner_server,self.client_ca)
        self.hits = 0
        self.peers = set()
        self.records = []
        self.proxy_tasks = set()
        self.backend_done = asyncio.Event()
        self.rejections = 0

        async def backend(request):
            # Real HTTP/WS after the TLS-terminating outer relay.
            if request.secure or request.headers.getall("Authorization",[]):
                return web.Response(status=403)
            ws=web.WebSocketResponse(max_msg_size=FRAME, compress=False)
            await ws.prepare(request)
            try:
                channel=InnerTLS(ws,self.inner_server_ctx,server=True)
                await channel.handshake(fingerprint(self.inner_client))
                # Client cannot send the bearer/payload until both peers are
                # authenticated: this encrypted challenge is sent only then.
                challenge=secrets.token_urlsafe(24)
                await channel.send_message(challenge.encode())
                raw=await channel.read_message()
                value=json.loads(raw)
                if value != {"challenge":challenge,"auth":AUTH,"payload":PAYLOAD}:
                    raise Reject("fixture_auth_or_replay")
                self.hits += 1
                self.peers.add(request.remote)
                await channel.send_message(b"fixture-ok")
            except (Reject, ValueError, UnicodeError, OSError):
                self.rejections += 1
            finally:
                await ws.close()
                self.backend_done.set()
            return ws

        backend_app=web.Application()
        backend_app.router.add_get("/fixture",backend)
        self.backend_runner=web.AppRunner(backend_app,access_log=None)
        await self.backend_runner.setup()
        self.backend_site=web.TCPSite(self.backend_runner,"127.0.0.1",0)
        await self.backend_site.start()
        self.backend_port=self.backend_site._server.sockets[0].getsockname()[1]

        async def relay(request):
            # Outer headers are not credentials; keep only a synthetic assertion.
            if not request.secure or request.headers.getall("Authorization",[]):
                return web.Response(status=403)
            source="127.0.0.2" if request.path=="/first" else "127.0.0.3"
            record={"up":[],"down":[]}
            self.records.append(record)
            self.backend_done.clear()
            downstream=web.WebSocketResponse(max_msg_size=FRAME,compress=False)
            await downstream.prepare(request)
            connector=TCPConnector(local_addr=(source,0))
            try:
                async with ClientSession(connector=connector) as session:
                    async with session.ws_connect(f"http://127.0.0.1:{self.backend_port}/fixture",max_msg_size=FRAME,compress=0) as upstream:
                        async def forward(src,dst,key):
                            async for frame in src:
                                if frame.type is WSMsgType.BINARY:
                                    # Synthetic capture; never log frame bytes.
                                    record[key].append(frame.data)
                                    if sum(map(len,record[key]))>TOTAL or len(record[key])>MAX_FRAMES:
                                        return
                                    await dst.send_bytes(frame.data)
                                elif frame.type is WSMsgType.TEXT:
                                    await dst.send_str(frame.data)
                                else:
                                    return
                        tasks=[asyncio.create_task(forward(downstream,upstream,"up")),
                               asyncio.create_task(forward(upstream,downstream,"down"))]
                        self.proxy_tasks.update(tasks)
                        try:
                            await asyncio.wait(tasks,timeout=TIMEOUT+1,return_when=asyncio.FIRST_COMPLETED)
                        finally:
                            for task in tasks:
                                task.cancel()
                            await asyncio.gather(*tasks,return_exceptions=True)
                            self.proxy_tasks.difference_update(tasks)
            finally:
                await downstream.close()
            return downstream

        proxy_app=web.Application()
        proxy_app.router.add_get("/first",relay)
        proxy_app.router.add_get("/second",relay)
        self.proxy_runner=web.AppRunner(proxy_app,access_log=None)
        await self.proxy_runner.setup()
        self.proxy_site=web.TCPSite(self.proxy_runner,"127.0.0.1",0,ssl_context=outer_server_ctx)
        await self.proxy_site.start()
        self.proxy_port=self.proxy_site._server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        for task in list(self.proxy_tasks):
            task.cancel()
        await asyncio.gather(*self.proxy_tasks,return_exceptions=True)
        await self.proxy_runner.cleanup()
        await self.backend_runner.cleanup()

    def address(self,path):
        return f"wss://127.0.0.1:{self.proxy_port}/{path}"

    async def transaction(self,path="first",pair=True,ca=None,hostname=INNER_HOST,
                          auth=AUTH,old_challenge=None,peer_pin=None,oversize=False):
        pair=self.inner_client if pair is True else pair
        ctx=inner_client_context(pair,ca or self.server_ca)
        async with ClientSession() as session:
            async with session.ws_connect(self.address(path),ssl=self.outer_client_ctx,
                                          max_msg_size=FRAME,compress=0) as ws:
                channel=InnerTLS(ws,ctx,server=False,hostname=hostname)
                await channel.handshake(peer_pin or fingerprint(self.inner_server))
                challenge=(await channel.read_message()).decode()
                if oversize:
                    await channel.raw_write(struct.pack("!I",MESSAGE+1))
                else:
                    await channel.send_message(json.dumps({"challenge":old_challenge or challenge,
                                               "auth":auth,"payload":PAYLOAD}).encode())
                reply=await channel.read_message()
        await asyncio.wait_for(self.backend_done.wait(),TIMEOUT+1)
        return reply,challenge

    async def assert_rejected(self,**kwargs):
        with self.assertRaises((Reject,OSError,ssl.SSLError,ClientConnectionError)):
            await self.transaction(**kwargs)
        await asyncio.wait_for(self.backend_done.wait(),TIMEOUT+1)

    async def test_true_inner_mutual_tls_across_terminating_relay_and_rotating_peers(self):
        for path in ("first","second"):
            reply,_=await self.transaction(path=path)
            self.assertEqual(reply,b"fixture-ok")
        self.assertEqual(self.hits,2)
        self.assertEqual(self.peers,{"127.0.0.2","127.0.0.3"})
        visible=b"".join(packet for record in self.records for direction in ("up","down") for packet in record[direction])
        self.assertNotIn(AUTH.encode(),visible)
        self.assertNotIn(PAYLOAD.encode(),visible)
        self.assertNotIn(b"fixture-ok",visible)

    async def test_wrong_cert_missing_cert_wrong_ca_sni_server_pin_and_bearer(self):
        for kwargs in ({"pair":self.other_client},{"pair":self.bad_client},{"pair":None},
                       {"ca":self.bad_ca},{"hostname":"wrong.invalid"},
                       {"peer_pin":"0"*64},{"auth":"wrong"}):
            await self.assert_rejected(**kwargs)
        self.assertEqual(self.hits,0)

    async def test_application_challenge_and_old_ciphertext_replay(self):
        _,old_challenge=await self.transaction()
        first_frames=list(self.records[0]["up"])
        await self.assert_rejected(old_challenge=old_challenge)
        async with ClientSession() as session:
            async with session.ws_connect(self.address("second"),ssl=self.outer_client_ctx,
                                          max_msg_size=FRAME,compress=0) as ws:
                for packet in first_frames:
                    try:
                        await ws.send_bytes(packet)
                    except (OSError,ConnectionError,ClientConnectionError):
                        break
                await asyncio.wait_for(self.backend_done.wait(),TIMEOUT+1)
        self.assertEqual(self.hits,1)

    async def test_oversize_plaintext_text_frame_and_idle(self):
        await self.assert_rejected(oversize=True)
        async with ClientSession() as session:
            async with session.ws_connect(self.address("first"),ssl=self.outer_client_ctx,
                                          max_msg_size=FRAME,compress=0) as ws:
                await ws.send_str("not TLS")
                await asyncio.wait_for(self.backend_done.wait(),TIMEOUT+1)
            async with session.ws_connect(self.address("second"),ssl=self.outer_client_ctx,
                                          max_msg_size=FRAME,compress=0) as ws:
                await asyncio.wait_for(self.backend_done.wait(),TIMEOUT+1)
        self.assertEqual(self.hits,0)

    async def test_frame_budget_is_fail_closed(self):
        channel=InnerTLS(None,inner_client_context(self.inner_client,self.server_ca),server=False,hostname=INNER_HOST)
        with self.assertRaises(Reject):
            channel.account(b"x"*(FRAME+1))
        for _ in range(MAX_FRAMES):
            channel.account(b"x")
        with self.assertRaises(Reject):
            channel.account(b"x")
        channel=InnerTLS(None,inner_client_context(self.inner_client,self.server_ca),server=False,hostname=INNER_HOST)
        for _ in range(TOTAL//FRAME):
            channel.account(b"x"*FRAME)
        with self.assertRaises(Reject):
            channel.account(b"x")
