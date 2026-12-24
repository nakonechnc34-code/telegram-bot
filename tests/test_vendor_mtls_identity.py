"""Only synthetic local TCP relay + ephemeral certs; no provider or live secrets."""
import asyncio
import hashlib
import ssl
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from utils.vendor_mtls_identity import actual_mtls_identity, client_context, server_context

HOST = "probe.invalid"
AUTHORITY = HOST + ":27017"


def cert_pair(root, label, issuer=None, host=None, client=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
    now = datetime.now(timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(name)
        .issuer_name(name if issuer is None else issuer[0].subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1))
        .not_valid_after(now+timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=issuer is None, path_length=0 if issuer is None else None), critical=True))
    if issuer is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage([
            ExtendedKeyUsageOID.CLIENT_AUTH if client else ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        if host is not None:
            builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
    cert = builder.sign(key if issuer is None else issuer[1], hashes.SHA256())
    certfile, keyfile = root/(label+".pem"), root/(label+".key")
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    keyfile.chmod(0o600)
    return cert, key, str(certfile), str(keyfile)


class IdentityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.ca = cert_pair(root, "ca")
        self.bad_ca = cert_pair(root, "badca")
        self.server = cert_pair(root, "server", self.ca, host=HOST)
        self.client = cert_pair(root, "client", self.ca, client=True)
        self.other_client = cert_pair(root, "other-client", self.ca, client=True)
        self.bad_client = cert_pair(root, "bad-client", self.bad_ca, client=True)
        self.fingerprint = hashlib.sha256(self.client[0].public_bytes(serialization.Encoding.DER)).hexdigest()
        self.hits = 0
        self.peers = set()

        async def handler(request):
            if not actual_mtls_identity(request, AUTHORITY, self.fingerprint):
                return web.Response(status=403)
            # Fixture-only auth. Existing production bearer and ACL must
            # remain additional independent gates in any future integration.
            if request.headers.getall("Authorization", []) != ["Synthetic fixture"]:
                return web.Response(status=403)
            self.hits += 1
            self.peers.add(request.transport.get_extra_info("peername")[0])
            return web.Response(text="fixture-ok")

        app = web.Application()
        app.router.add_post("/fixture", handler)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        ctx = server_context(self.server[2], self.server[3], self.ca[2])
        self.tls_site = web.TCPSite(self.runner, "127.0.0.1", 0, ssl_context=ctx)
        await self.tls_site.start()
        self.plain_site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.plain_site.start()
        self.tls_port = self.tls_site._server.sockets[0].getsockname()[1]
        self.plain_port = self.plain_site._server.sockets[0].getsockname()[1]
        # Two independent raw TCP pass-through relays emulate changing
        # transport peers, but do not terminate TLS or inspect HTTP.
        self.relay_tasks = set()
        self.relays = []
        for source in ("127.0.0.2", "127.0.0.3"):
            self.relays.append(await asyncio.start_server(
                lambda reader, writer, src=source: self.relay(reader, writer, src), "127.0.0.1", 0))

    async def asyncTearDown(self):
        for relay in self.relays:
            relay.close()
            await relay.wait_closed()
        for task in list(self.relay_tasks):
            task.cancel()
        await asyncio.gather(*self.relay_tasks, return_exceptions=True)
        await self.runner.cleanup()

    async def relay(self, reader, writer, source):
        task = asyncio.current_task()
        self.relay_tasks.add(task)
        upstream_writer = None
        try:
            upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", self.tls_port, local_addr=(source,0))
            async def copy(src, dst):
                while data := await src.read(8192):
                    dst.write(data)
                    await dst.drain()
            tasks = [asyncio.create_task(copy(reader, upstream_writer)),
                     asyncio.create_task(copy(upstream_reader, writer))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            writer.close()
            if upstream_writer is not None:
                upstream_writer.close()
            self.relay_tasks.discard(task)

    def context(self, certificate=None, ca=None):
        pair = certificate or self.client
        return client_context(pair[2], pair[3], (ca or self.ca)[2])

    async def request(self, port, ctx, *, hostname=HOST, authority=AUTHORITY,
                      auth="Synthetic fixture", forwarded=False):
        kwargs = {"ssl": ctx, "server_hostname": hostname} if ctx else {}
        reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port, **kwargs), 5)
        try:
            headers = (f"POST /fixture HTTP/1.1\r\nHost: {authority}\r\n"
                       f"Authorization: {auth}\r\nContent-Length: 0\r\n"
                       "Connection: close\r\n")
            if forwarded:
                headers += "X-Forwarded-Proto: https\r\nX-Forwarded-For: 10.1.1.1\r\n"
            writer.write((headers+"\r\n").encode())
            await writer.drain()
            response = await asyncio.wait_for(reader.read(4096), 5)
            return response
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ssl.SSLError):
                pass

    async def test_real_tls_and_independent_bearer_through_each_tcp_relay(self):
        for relay in self.relays:
            port = relay.sockets[0].getsockname()[1]
            response = await self.request(port,self.context())
            self.assertIn(b"200 OK",response)
        self.assertEqual(self.hits,2)
        self.assertEqual(self.peers,{"127.0.0.2","127.0.0.3"})
        self.assertIn(b"403 Forbidden",await self.request(self.tls_port,self.context(),auth="wrong"))
        self.assertEqual(self.hits,2)

    async def test_http_forwarded_header_and_private_peer_do_not_authenticate(self):
        self.assertIn(b"403 Forbidden",await self.request(self.plain_port,None,forwarded=True))
        self.assertEqual(self.hits,0)

    async def test_valid_ca_but_wrong_client_fingerprint_and_wrong_host(self):
        self.assertIn(b"403 Forbidden",await self.request(self.tls_port,self.context(self.other_client)))
        self.assertIn(b"403 Forbidden",await self.request(self.tls_port,self.context(),authority="wrong.invalid:27017"))
        self.assertEqual(self.hits,0)

    async def test_unknown_server_ca_and_wrong_sni_are_rejected(self):
        with self.assertRaises((OSError,ssl.SSLError)):
            await self.request(self.tls_port,self.context(ca=self.bad_ca))
        with self.assertRaises((OSError,ssl.SSLError)):
            await self.request(self.tls_port,self.context(),hostname="wrong.invalid")
        self.assertEqual(self.hits,0)

    async def test_required_client_cert_and_wrong_ca(self):
        no_cert=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        no_cert.load_verify_locations(cafile=self.ca[2])
        for context in (no_cert,self.context(self.bad_client)):
            # In TLS1.3 the client may finish its side before the server
            # rejects the client certificate; no HTTP success is accepted.
            try:
                value=await self.request(self.tls_port,context)
            except (OSError,ssl.SSLError):
                value=b""
            self.assertNotIn(b"200 OK",value)
        self.assertEqual(self.hits,0)
