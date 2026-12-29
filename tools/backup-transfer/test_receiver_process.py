"""Root-controlled fixture; receiver is a separate unprivileged Linux process."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import secrets
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

SOURCE = Path(__file__).with_name("receiver.py").resolve()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def cmd(cwd, *args):
    return subprocess.run(["openssl", *args], cwd=cwd, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def fp(path):
    return sha(ssl.PEM_cert_to_DER_cert(path.read_text()))


class ReceiverProcess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0:
            raise RuntimeError("root fixture supervisor needed, receiver itself is nonroot")
        account = pwd.getpwnam("nobody")
        if account.pw_uid == 0 or account.pw_gid == 0:
            raise RuntimeError("no unprivileged test identity")
        cls.uid, cls.gid = account.pw_uid, account.pw_gid
        cls.top = tempfile.TemporaryDirectory(prefix="wokker-transfer-test-", dir="/var/lib")
        cls.base = Path(cls.top.name)
        os.chown(cls.base, 0, cls.gid)
        cls.base.chmod(0o750)
        cls.script = cls.base / "receiver.py"
        cls.script.write_bytes(SOURCE.read_bytes())
        cls.script.chmod(0o444)
        recipient = cls.base / "recipient"
        recipient.mkdir(mode=0o700)
        cmd(recipient, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=synthetic-encryption-recipient", "-keyout","recipient.key",
            "-out","recipient.pem")
        encryptor = cls.base / "source"
        encryptor.mkdir(mode=0o700)
        (encryptor / "recipient.pem").write_bytes((recipient / "recipient.pem").read_bytes())
        cls.plain = b"SYNTHETIC TRANSFER; NO WOKKER DATA\n" * 8000
        (encryptor / "generated.txt").write_bytes(cls.plain)
        cmd(encryptor, "cms","-encrypt","-binary","-aes-256-gcm","-in","generated.txt",
            "-outform","DER","-out","generated.enc","recipient.pem")
        cls.cipher = (encryptor / "generated.enc").read_bytes()
        assert cls.plain not in cls.cipher
        assert {p.name for p in encryptor.iterdir()} == {
            "recipient.pem","generated.txt","generated.enc"}

    @classmethod
    def tearDownClass(cls):
        cls.top.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=self.base)
        self.directory = Path(self.temp.name)
        os.chown(self.directory, 0, self.gid)
        self.directory.chmod(0o750)
        self.clients = self.directory / "fixture-clients"
        self.clients.mkdir(mode=0o700)
        p = self.clients
        cmd(p,"req","-x509","-newkey","rsa:2048","-nodes","-days","1",
            "-subj","/CN=synthetic-run-ca","-keyout","ca.key","-out","ca.pem")
        for name, usage in (("server","serverAuth"),("writer","clientAuth"),
                            ("reader","clientAuth"),("wrong","clientAuth")):
            cmd(p,"req","-new","-newkey","rsa:2048","-nodes","-subj","/CN="+name,
                "-keyout",name+".key","-out",name+".csr")
            ext = "basicConstraints=critical,CA:FALSE\nextendedKeyUsage="+usage+"\n"
            if name == "server":
                ext += "subjectAltName=DNS:localhost\n"
            (p / "extensions").write_text(ext)
            cmd(p,"x509","-req","-in",name+".csr","-CA","ca.pem","-CAkey","ca.key",
                "-CAcreateserial","-days","1","-extfile","extensions","-out",name+".pem")
        for name in ("ca.pem","server.pem","server.key"):
            target = self.directory / name
            target.write_bytes((p / name).read_bytes())
            os.chown(target, 0, self.gid)
            target.chmod(0o440)
        self.spool = self.directory / "spool"
        self.spool.mkdir(mode=0o700)
        os.chown(self.spool, self.uid, self.gid)
        self.plan = {"version":1,"enabled":True,"run_id":secrets.token_hex(16),
                     "expires":int(time.time())+60,"port":0,"uid":self.uid,"gid":self.gid,
                     "max_bytes":len(self.cipher),
                     "ca_sha256":sha((p / "ca.pem").read_bytes()),
                     "server_sha256":fp(p / "server.pem"),
                     "writer_sha256":fp(p / "writer.pem"),
                     "reader_sha256":fp(p / "reader.pem"),
                     "artifacts":{"archive":{"size":len(self.cipher),"sha256":sha(self.cipher)}}}
        self.root = self.spool / self.plan["run_id"]
        self.write_plan()
        self.process = None

    def write_plan(self, raw=None):
        target = self.directory / "plan.json"
        target.write_bytes(raw if raw is not None else json.dumps(self.plan).encode())
        os.chown(target, 0, self.gid)
        target.chmod(0o440)

    def invoke(self, enabled=True, root=False):
        args = [sys.executable,"-I","-B",str(self.script)]
        if enabled:
            args += ["--enable-temporary-transfer","--config-dir",str(self.directory)]
        return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env={"PATH":"/usr/bin:/bin","LANG":"C"},
                                user=0 if root else self.uid,
                                group=0 if root else self.gid, extra_groups=[])

    def start(self):
        self.process = self.invoke()
        self.assertTrue(select.select([self.process.stdout],[],[],5)[0])
        line = self.process.stdout.readline()
        if not line.startswith("{"):
            out, err = self.process.communicate(timeout=5)
            diagnostic = subprocess.run(
                [sys.executable,"-I","-B","-c",
                 "import runpy,sys; from pathlib import Path; "
                 "m=runpy.run_path(sys.argv[1]); "
                 "m['load_plan'](Path(sys.argv[2]))",
                 str(self.script),str(self.directory)],
                user=self.uid,group=self.gid,extra_groups=[],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                timeout=5,env={"PATH":"/usr/bin:/bin","LANG":"C"})
            self.fail(f"synthetic start: {line}{out}{err}; plan check: {diagnostic.stderr}")
        ready = json.loads(line)
        self.assertEqual(ready["state"],"ready")
        self.port = ready["port"]
        self.assertGreater(self.port,1023)

    def stopped(self, code=2):
        self.assertEqual(self.process.wait(5),code)
        self.process.communicate()

    def tearDown(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            try:
                self.process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.communicate()
                self.fail("receiver did not terminate on fixture stop")
        self.temp.cleanup()

    def path(self, kind="archive"):
        return f"/transfer/{self.plan['run_id']}/{kind}/archive"

    def client(self, role="writer", method="PUT", path=None, body=None,
               length=None, hostname="localhost", pin=None, extra=b"",
               drop=False):
        p = self.clients
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_3
        ctx.load_verify_locations(cafile=str(p / "ca.pem"))
        if role:
            ctx.load_cert_chain(str(p / (role+".pem")),str(p / (role+".key")))
        body = self.cipher if body is None and method == "PUT" else (body or b"")
        with socket.create_connection(("127.0.0.1",self.port),timeout=4) as raw:
            with ctx.wrap_socket(raw,server_hostname=hostname) as conn:
                if sha(conn.getpeercert(binary_form=True)) != (pin or self.plan["server_sha256"]):
                    raise ssl.SSLError("leaf pin mismatch")
                header = (f"{method} {path or self.path()} HTTP/1.1\r\n"
                          "Host: localhost\r\nConnection: close\r\n").encode()
                if method == "PUT":
                    header += (f"Content-Length: {len(body) if length is None else length}\r\n"
                               "Content-Type: application/octet-stream\r\n").encode()
                conn.sendall(header+extra+b"\r\n"+body)
                if drop:
                    conn.shutdown(socket.SHUT_RDWR)
                    return 0,b""
                received = bytearray()
                while True:
                    try:
                        chunk = conn.recv(65536)
                    except ConnectionResetError:
                        if received:
                            break
                        raise
                    if not chunk:
                        break
                    received += chunk
        if not received:
            return 0,b""
        head, data = received.split(b"\r\n\r\n",1)
        size = int(next(l for l in head.split(b"\r\n")
                        if l.startswith(b"Content-Length: ")).split(b": ")[1])
        self.assertEqual(size,len(data))
        return int(head.split(b" ")[1]),bytes(data)

    def test_capacity_boundary(self):
        spec = importlib.util.spec_from_file_location("receiver_capacity_fixture",SOURCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        need = 10
        with patch.object(module.os,"statvfs",return_value=SimpleNamespace(
                f_bavail=need+module.RESERVE-1,f_frsize=1)):
            with self.assertRaises(module.Reject) as err:
                module.capacity(self.root,need)
            self.assertEqual(err.exception.status,507)
        with patch.object(module.os,"statvfs",return_value=SimpleNamespace(
                f_bavail=need+module.RESERVE,f_frsize=1)):
            module.capacity(self.root,need)

    def test_default_off_and_root_refused(self):
        for enabled,root,expected,out in ((False,False,0,"OFF"),(True,True,2,"HOLD")):
            proc = self.invoke(enabled,root)
            stdout, stderr = proc.communicate(timeout=5)
            self.assertEqual((proc.returncode,stdout.strip()),(expected,out))
            self.assertEqual(stderr,"")
        self.assertFalse(any(self.spool.iterdir()))

    def test_plan_fail_closed(self):
        original = dict(self.plan)
        for key,value in (("enabled",False),("uid",0),("max_bytes",1),("max_bytes",8*1024**3+1),
                          ("expires",int(time.time())-1),("server_sha256","0"*64),
                          ("ca_sha256","0"*64),("reader_sha256",self.plan["writer_sha256"]),
                          ("artifacts",{"../evil":{"size":1,"sha256":"a"*64}})):
            self.plan = dict(original)
            self.plan[key] = value
            self.write_plan()
            proc = self.invoke()
            out,err = proc.communicate(timeout=5)
            self.assertEqual((proc.returncode,out.strip(),err),(2,"HOLD",""),key)
        self.plan = original
        raw = json.dumps(self.plan).encode()
        self.write_plan(raw[:-1]+b',"enabled":true}')
        proc = self.invoke()
        out,_ = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode,out.strip()),(2,"HOLD"))
        self.write_plan()
        (self.directory / "plan.json").chmod(0o660)
        proc = self.invoke()
        out,_ = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode,out.strip()),(2,"HOLD"))
        self.assertFalse(any(self.spool.iterdir()))
        self.write_plan()
        target = self.directory / "plan.json"
        moved = self.directory / "renamed-plan.json"
        target.rename(moved)
        target.symlink_to(moved.name)
        proc = self.invoke()
        out,_ = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode,out.strip()),(2,"HOLD"))
        target.unlink()
        moved.rename(target)
        os.chown(target,self.uid,self.gid)
        proc = self.invoke()
        out,_ = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode,out.strip()),(2,"HOLD"))
        self.assertFalse(any(self.spool.iterdir()))

    def test_actual_process_roundtrip_and_restart_denial(self):
        self.start()
        self.assertEqual(self.client("reader","GET")[0],404)
        status, receipt = self.client()
        self.assertEqual(status,201)
        expected = {"run_id":self.plan["run_id"],"artifact":"archive",
                    **self.plan["artifacts"]["archive"]}
        self.assertEqual(json.loads(receipt),expected)
        final = self.root / "archive.committed"
        self.assertEqual((final / "manifest.json").read_bytes(),receipt)
        self.assertEqual((final / "archive.enc").stat().st_uid,self.uid)
        self.assertEqual(self.client(body=b"",length=len(self.cipher))[0],409)
        self.assertEqual(self.client("writer","GET")[0],403)
        self.assertEqual(self.client("reader",body=b"",length=len(self.cipher))[0],403)
        self.assertEqual(self.client("reader","GET",self.path("receipt")),(200,receipt))
        status,data = self.client("reader","GET")
        self.assertEqual((status,sha(data)),(200,expected["sha256"]))
        recipient = self.base / "recipient"
        (recipient / "download.enc").write_bytes(data)
        clear = cmd(recipient,"cms","-decrypt","-binary","-inform","DER","-in",
                    "download.enc","-recip","recipient.pem","-inkey","recipient.key")
        self.assertEqual(clear,self.plain)
        self.process.terminate()
        self.stopped(0)
        restart = self.invoke()
        out,_ = restart.communicate(timeout=5)
        self.assertEqual((restart.returncode,out.strip()),(2,"HOLD"))
        self.assertEqual((final / "archive.enc").read_bytes(),self.cipher)

    def test_auth_paths_and_framing(self):
        self.start()
        self.assertEqual(self.client("wrong",body=b"",length=len(self.cipher))[0],403)
        with self.assertRaises((OSError,ssl.SSLError)):
            self.client(None)
        with self.assertRaises(ssl.SSLError):
            self.client(hostname="wrong.example")
        with self.assertRaises(ssl.SSLError):
            self.client(pin="0"*64)
        for path in ("/transfer/other/archive/archive",self.path()+"?query",
                     self.path()+"/../archive",self.path().replace("archive/archive","archive/%61rchive")):
            self.assertEqual(self.client(path=path,body=b"",length=len(self.cipher))[0],404)
        self.assertEqual(self.client(body=b"",length=1)[0],400)
        self.assertEqual(self.client(body=b"",length=len(self.cipher),extra=b"Transfer-Encoding: chunked\r\n")[0],400)
        self.assertEqual(self.client(body=b"",length=len(self.cipher),extra=b"Content-Length: 1\r\n")[0],400)
        self.assertFalse((self.root / "archive.attempted").exists())

    def test_wrong_digest_aborts_and_no_restart(self):
        self.start()
        self.assertEqual(self.client(body=b"x"*len(self.cipher))[0],0)
        self.stopped()
        self.assertTrue((self.root / "archive.attempted").exists())
        self.assertTrue((self.root / "aborted").exists())
        self.assertFalse((self.root / "archive.committed").exists())
        proc = self.invoke()
        out,_ = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode,out.strip()),(2,"HOLD"))

    def test_disconnect_unknown_completion(self):
        self.start()
        self.client(drop=True)
        for _ in range(50):
            if (self.root / "archive.attempted").exists():
                break
            time.sleep(.05)
        self.assertTrue((self.root / "archive.attempted").exists())
        for _ in range(50):
            if self.process.poll() is not None or (self.root / "archive.committed").exists():
                break
            time.sleep(.05)
        final = self.root / "archive.committed"
        if final.exists():
            self.assertEqual(sha((final / "archive.enc").read_bytes()),sha(self.cipher))
        if self.process.poll() is None:
            try:
                self.assertEqual(self.client(body=b"",length=len(self.cipher))[0],409)
            except OSError:
                self.stopped()
            else:
                self.process.terminate()
                self.stopped(0)
        else:
            self.assertEqual(self.process.returncode,2)
        proc = self.invoke()
        out,_ = proc.communicate(timeout=5)
        self.assertEqual((proc.returncode,out.strip()),(2,"HOLD"))

    def test_corruption_and_expiry(self):
        self.start()
        self.assertEqual(self.client()[0],201)
        (self.root / "archive.committed" / "manifest.json").write_bytes(b"bad")
        self.assertEqual(self.client("reader","GET")[0],0)
        self.stopped()
        self.assertTrue((self.root / "aborted").exists())

    def test_ttl_stops_listener(self):
        self.plan["expires"] = int(time.time())+3
        self.write_plan()
        self.start()
        self.stopped(0)
        with self.assertRaises(OSError):
            self.client()


if __name__ == "__main__":
    unittest.main()
