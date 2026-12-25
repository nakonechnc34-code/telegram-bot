import asyncio
from datetime import datetime, timezone, timedelta
import hashlib
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from scripts import vendor_reverse_tls_listener as listener
from utils import vendor_reverse_tls_probe as probe


class ConfigTest(unittest.IsolatedAsyncioTestCase):
    def env(self):
        return {probe.PREFIX+"ENABLED":"1", probe.PREFIX+"RUN_ID":"12345678-1234-1234-1234-123456789abc",
                probe.PREFIX+"IP":"8.8.8.8",probe.PREFIX+"UNTIL":"2026-01-01T00:05:00+00:00"}
    def test_strict_scope(self):
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.assertIsNotNone(probe.config(self.env(),now))
        for address in ("127.0.0.1","169.254.169.254","10.0.0.1","224.0.0.1","https://8.8.8.8","8.8.8.8:8443","example.com","::1"):
            e=self.env();e[probe.PREFIX+"IP"]=address
            self.assertIsNone(probe.config(e,now))
        for expiry in ("2025-12-31T23:59:00+00:00","2026-01-01T00:16:00+00:00","2026-01-01T00:05:00"):
            e=self.env();e[probe.PREFIX+"UNTIL"]=expiry
            self.assertIsNone(probe.config(e,now))
        self.assertIsNone(probe.config({},now))
    async def test_disabled_no_secrets_no_marker_no_connection(self):
        with patch.object(probe,"config",return_value=None), patch.object(probe,"client_context") as secrets, patch.object(probe,"mark_once") as mark, patch.object(probe,"_exchange") as exchange:
            await probe.run()
            secrets.assert_not_called();mark.assert_not_called();exchange.assert_not_called()
    async def test_consumed_no_secrets_no_connection(self):
        with patch.object(probe,"config",return_value=("id","8.8.8.8","test")),patch.object(probe.asyncio,"sleep"),patch.object(probe,"mark_once",return_value=False),patch.object(probe,"client_context") as secrets,patch.object(probe,"_exchange") as exchange:
            await probe.run()
            secrets.assert_not_called();exchange.assert_not_called()


@unittest.skipUnless(shutil.which("openssl"), "requires openssl test fixture")
class TLSTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.p=Path(cls.tmp.name)
        def run(*cmd):
            return subprocess.run(cmd,cwd=cls.p,check=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL).stdout
        for c in ("server-ca","client-ca","bad-ca"):
            run("openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN="+c,"-keyout",c+".key","-out",c+".crt")
        for name,ca,usage,san in (("server","server-ca","serverAuth","IP:127.0.0.1"),("client","client-ca","clientAuth","DNS:probe.invalid"),("other","client-ca","clientAuth","DNS:other.invalid")):
            (cls.p/(name+".ext")).write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage="+usage+"\nsubjectAltName="+san+"\n")
            run("openssl","req","-new","-newkey","rsa:2048","-nodes","-subj","/CN="+name,"-keyout",name+".key","-out",name+".csr")
            run("openssl","x509","-req","-in",name+".csr","-CA",ca+".crt","-CAkey",ca+".key","-CAcreateserial","-days","1","-extfile",name+".ext","-out",name+".crt")
        cls.fp=hashlib.sha256(run("openssl","x509","-in","client.crt","-outform","DER")).hexdigest()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    async def asyncSetUp(self):
        p=self.p
        self.server=listener.Server(("127.0.0.1",0),listener.context(True,p/"client-ca.crt",p/"server.crt",p/"server.key"),"127.0.0.1",self.fp)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()

    async def asyncTearDown(self):
        await asyncio.to_thread(self.server.shutdown)
        self.server.server_close()
        self.thread.join(timeout=2)

    def ctx(self,ca="server-ca",client="client"):
        if client is None:
            return ssl.create_default_context(cafile=str(self.p/(ca+".crt")))
        e={probe.PREFIX+name:(self.p/file).read_text() for name,file in (("SERVER_CA_PEM",ca+".crt"),("CLIENT_CERT_PEM",client+".crt"),("CLIENT_KEY_PEM",client+".key"))}
        return probe.client_context(e)

    async def exchange(self,ctx):
        return await asyncio.wait_for(probe._exchange("127.0.0.1",ctx,self.server.server_port),timeout=4)

    async def test_verified_response(self):
        self.assertTrue(await self.exchange(self.ctx()))

    async def test_fixture_body_exact(self):
        with patch.object(listener,"BODY",b'{"state":"wrong","fixture":"wokker-reverse-tls-v1"}'):
            self.assertFalse(await self.exchange(self.ctx()))

    async def test_redirect_not_followed(self):
        def redirect(handler):
            handler.send_response(302)
            handler.send_header("Location","https://127.0.0.1:8443/other")
            handler.end_headers()
        with patch.object(listener.Handler,"do_GET",redirect):
            self.assertFalse(await self.exchange(self.ctx()))

    async def test_temporary_private_files_cleanup(self):
        paths=[]
        original=tempfile.TemporaryDirectory
        def remember(*a,**kw):
            instance=original(*a,**kw)
            paths.append(Path(instance.name))
            return instance
        with patch.object(probe.tempfile,"TemporaryDirectory",side_effect=remember):
            self.ctx()
        self.assertEqual(len(paths),1)
        self.assertFalse(paths[0].exists())

    async def test_untrusted_ca(self):
        with self.assertRaises((OSError,asyncio.IncompleteReadError)):
            await self.exchange(self.ctx(ca="bad-ca"))

    async def test_wrong_leaf_same_ca(self):
        with self.assertRaises((OSError,asyncio.IncompleteReadError)):
            await self.exchange(self.ctx(client="other"))

    async def test_no_client_cert(self):
        with self.assertRaises((OSError,asyncio.IncompleteReadError)):
            await self.exchange(self.ctx(client=None))

    async def test_wrong_ip_identity(self):
        ctx=self.ctx()
        with self.assertRaises(ssl.SSLCertVerificationError):
            await asyncio.open_connection("127.0.0.1",self.server.server_port,ssl=ctx,server_hostname="127.0.0.2")
