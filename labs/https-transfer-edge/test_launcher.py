"""Actual Linux processes, only loopback, generated test certs and bytes."""
import hashlib,json,os,pwd,secrets,select,shutil,socket,ssl,subprocess,sys,tempfile,time,unittest
from pathlib import Path

PACKAGE=Path(__file__).resolve().parent
def sha(x): return hashlib.sha256(x).hexdigest()
def fp(p): return sha(ssl.PEM_cert_to_DER_cert(p.read_text()))
def cmd(p,*args):
    return subprocess.run(["openssl",*args],cwd=p,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE).stdout

class Edge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid()!=0: raise RuntimeError("root fixture supervisor required")
        receiver=pwd.getpwnam("nobody"); edge=pwd.getpwnam("daemon")
        cls.uid,cls.gid=receiver.pw_uid,receiver.pw_gid
        cls.euid,cls.egid=edge.pw_uid,edge.pw_gid
        assert cls.uid!=cls.euid and cls.gid!=cls.egid and min(cls.uid,cls.gid,cls.euid,cls.egid)>0
        cls.temp=tempfile.TemporaryDirectory(prefix="wokker-edge-fixture-",dir="/var/lib")
        cls.base=Path(cls.temp.name); os.chown(cls.base,0,cls.gid); cls.base.chmod(0o750)
        cls.package=cls.base/"code"; cls.package.mkdir(mode=0o755)
        for name in ("launcher.py","receiver-pinned.py","policy-891.py"):
            target=cls.package/name; shutil.copyfile(PACKAGE/name,target); target.chmod(0o444)
        recipient=cls.base/"recipient"; recipient.mkdir(mode=0o700)
        cmd(recipient,"req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=synthetic-recipient","-keyout","recipient.key","-out","recipient.pem")
        source=cls.base/"source"; source.mkdir(mode=0o700)
        (source/"recipient.pem").write_bytes((recipient/"recipient.pem").read_bytes())
        cls.plain=b"GENERATED SYNTHETIC TRANSFER ONLY\n"*8000
        (source/"payload.txt").write_bytes(cls.plain)
        cmd(source,"cms","-encrypt","-aes-256-gcm","-binary","-in","payload.txt","-outform","DER","-out","archive.enc","recipient.pem")
        cls.cipher=(source/"archive.enc").read_bytes()
        assert cls.plain not in cls.cipher and not (source/"recipient.key").exists()

    @classmethod
    def tearDownClass(cls):
        path=cls.base
        cls.temp.cleanup()
        assert not path.exists()

    def setUp(self):
        self.temp_run=tempfile.TemporaryDirectory(dir=self.base)
        self.directory=Path(self.temp_run.name); os.chown(self.directory,0,self.gid); self.directory.chmod(0o750)
        self.clients=self.directory/"clients"; self.clients.mkdir(mode=0o700)
        p=self.clients
        cmd(p,"req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=synthetic-ca","-keyout","ca.key","-out","ca.pem")
        for name,kind in (("server","serverAuth"),("writer","clientAuth"),("reader","clientAuth"),("other","clientAuth")):
            cmd(p,"req","-new","-newkey","rsa:2048","-nodes","-subj","/CN="+name,"-keyout",name+".key","-out",name+".csr")
            ext="basicConstraints=critical,CA:FALSE\nextendedKeyUsage="+kind+"\n"
            if name=="server": ext+="subjectAltName=IP:127.0.0.1\n"
            (p/"extensions").write_text(ext)
            cmd(p,"x509","-req","-in",name+".csr","-CA","ca.pem","-CAkey","ca.key","-CAcreateserial","-days","1","-extfile","extensions","-out",name+".pem")
        for n in ("ca.pem","server.pem","server.key"):
            target=self.directory/n; target.write_bytes((p/n).read_bytes()); os.chown(target,0,self.gid); target.chmod(0o440)
        self.spool=self.directory/"spool"; self.spool.mkdir(mode=0o700); os.chown(self.spool,self.uid,self.gid)
        self.edge={"version":1,"synthetic":True,"public":False,"server_ip":"127.0.0.1","allowed_ip":"127.0.0.1","edge_uid":self.euid,"edge_gid":self.egid,"expires":int(time.time())+30,"run_id":secrets.token_hex(16)}
        self.plan={"version":1,"enabled":True,"run_id":self.edge["run_id"],"expires":self.edge["expires"],"port":0,"uid":self.uid,"gid":self.gid,"max_bytes":len(self.cipher),"ca_sha256":sha((p/"ca.pem").read_bytes()),"server_sha256":fp(p/"server.pem"),"writer_sha256":fp(p/"writer.pem"),"reader_sha256":fp(p/"reader.pem"),"artifacts":{"synthetic-archive":{"size":len(self.cipher),"sha256":sha(self.cipher)}}}
        self.root=self.spool/self.edge["run_id"]
        self.write_plans()
        self.process=None

    def write_plans(self):
        for name,data,mode,gid in (("edge.json",self.edge,0o400,0),("plan.json",self.plan,0o440,self.gid)):
            p=self.directory/name; p.write_text(json.dumps(data)); os.chown(p,0,gid); p.chmod(mode)

    def invoke(self,flags=None):
        flags=["--test-only","--local-fixture","--config-dir",str(self.directory)] if flags is None else flags
        return subprocess.Popen([sys.executable,"-I","-B",str(self.package/"launcher.py"),*flags],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)

    def start(self):
        self.process=self.invoke()
        self.assertTrue(select.select([self.process.stdout],[],[],8)[0])
        line=self.process.stdout.readline()
        if not line.startswith("{"):
            out,err=self.process.communicate(timeout=5)
            self.fail(f"synthetic launcher did not start: {line}{out}{err}")
        ready=json.loads(line); self.assertEqual(ready["state"],"synthetic-edge-ready")
        self.port=ready["port"]
        children=Path(f"/proc/{self.process.pid}/task/{self.process.pid}/children")
        for _ in range(50):
            pids=children.read_text().split()
            if len(pids)==2:
                stats=[Path(f"/proc/{pid}/status").read_text() for pid in pids]
                ids={int(next(l for l in s.splitlines() if l.startswith("Uid:")).split()[1]) for s in stats}
                if ids=={self.uid,self.euid}: break
            time.sleep(.02)
        self.assertEqual(ids,{self.uid,self.euid})
        self.assertTrue(all("CapEff:\t0000000000000000" in s for s in stats))
        self.pids=pids

    def stop(self,expected=0):
        self.process.terminate()
        out,err=self.process.communicate(timeout=8)
        self.assertEqual((self.process.returncode,err),(expected,""))
        if expected==0: self.assertIn("SYNTHETIC_LISTENERS_CLOSED",out)
        for pid in self.pids: self.assertFalse(Path(f"/proc/{pid}").exists())
        with self.assertRaises(OSError): socket.create_connection(("127.0.0.1",self.port),timeout=1)

    def tearDown(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try: self.process.communicate(timeout=8)
            except subprocess.TimeoutExpired: self.process.kill(); self.process.communicate(); self.fail("launcher cleanup timeout")
        p=self.directory; self.temp_run.cleanup(); self.assertFalse(p.exists())

    def request(self,role="writer",method="PUT",kind="archive",source="127.0.0.1",pin=None,host="127.0.0.1",probe=False):
        p=self.clients
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version=context.maximum_version=ssl.TLSVersion.TLSv1_3
        context.load_verify_locations(cafile=str(p/"ca.pem"))
        if role: context.load_cert_chain(str(p/(role+".pem")),str(p/(role+".key")))
        with socket.create_connection(("127.0.0.1",self.port),timeout=4,source_address=(source,0)) as raw:
            with context.wrap_socket(raw,server_hostname=host) as conn:
                if sha(conn.getpeercert(binary_form=True))!=(pin or self.plan["server_sha256"]): raise ssl.SSLError("leaf pin mismatch")
                header=f"{method} /transfer/{self.edge['run_id']}/{kind}/synthetic-archive HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n".encode()
                if method=="PUT":
                    header+=f"Content-Length: {len(self.cipher)}\r\nContent-Type: application/octet-stream\r\n".encode()
                conn.sendall(header+b"\r\n"+(self.cipher if method=="PUT" and not probe else b""))
                data=bytearray()
                while True:
                    part=conn.recv(65536)
                    if not part: break
                    data+=part
        if not data: return 0,b""
        h,b=data.split(b"\r\n\r\n",1)
        return int(h.split(b" ")[1]),bytes(b)

    def test_roundtrip_raw_peer_and_mtls(self):
        self.start()
        with self.assertRaises((OSError,ssl.SSLError)): self.request(source="127.0.0.2")
        self.assertFalse((self.root/"synthetic-archive.attempted").exists())
        with self.assertRaises((OSError,ssl.SSLError)): self.request(role=None)
        with self.assertRaises(ssl.SSLError): self.request(host="wrong.example")
        with self.assertRaises(ssl.SSLError): self.request(pin="0"*64)
        self.assertEqual(self.request("other",probe=True)[0],403)
        self.assertEqual(self.request("reader",probe=True)[0],403)
        local=self.clients
        (local/"archive.enc").write_bytes(self.cipher)
        metadata={"version":1,"synthetic":True,"public":False,"server_ip":"127.0.0.1","port":self.port,"expires":self.plan["expires"],"run_id":self.edge["run_id"],**self.plan["artifacts"]["synthetic-archive"]}
        metadata.update({k:self.plan[k] for k in ("ca_sha256","server_sha256","writer_sha256","reader_sha256")})
        (local/"client.json").write_text(json.dumps(metadata))
        def client(action):
            return subprocess.run([sys.executable,"-I","-B",str(PACKAGE/"client.py"),"--test-only","--local-fixture","--private-files-reviewed","--directory",str(local),action],capture_output=True,text=True,timeout=10)
        result=client("--upload")
        self.assertEqual((result.returncode,result.stdout.strip(),result.stderr),(0,"SYNTHETIC_DIGEST_VERIFIED",""))
        receipt=(local/"upload.receipt.json").read_bytes()
        expected={"run_id":self.edge["run_id"],"artifact":"synthetic-archive",**self.plan["artifacts"]["synthetic-archive"]}
        self.assertEqual(json.loads(receipt),expected)
        self.assertEqual(client("--upload").returncode,2)
        self.assertEqual(self.request("writer","GET")[0],403)
        self.assertEqual(self.request(probe=True)[0],409)
        result=client("--download")
        self.assertEqual((result.returncode,result.stdout.strip(),result.stderr),(0,"SYNTHETIC_DIGEST_VERIFIED",""))
        data=(local/"download.enc").read_bytes()
        self.assertEqual(sha(data),expected["sha256"])
        self.assertEqual((local/"download.receipt.json").read_bytes(),receipt)
        self.assertEqual(client("--download").returncode,2)
        recipient=self.base/"recipient"; (recipient/"download.enc").write_bytes(data)
        self.assertEqual(cmd(recipient,"cms","-decrypt","-binary","-inform","DER","-in","download.enc","-recip","recipient.pem","-inkey","recipient.key"),self.plain)
        self.stop()

    def test_expiry_closes_both_processes(self):
        self.edge["expires"]=self.plan["expires"]=int(time.time())+3
        self.write_plans(); self.start()
        out,err=self.process.communicate(timeout=8)
        self.assertEqual((self.process.returncode,err),(0,""))
        self.assertIn("SYNTHETIC_LISTENERS_CLOSED",out)
        for pid in self.pids: self.assertFalse(Path(f"/proc/{pid}").exists())
        with self.assertRaises(OSError): socket.create_connection(("127.0.0.1",self.port),timeout=1)

    def test_off_and_invalid_public_mode_without_binding(self):
        for flags,expected in (([],"OFF"),(["--test-only","--approved-public-synthetic","--config-dir",str(self.directory)],"HOLD")):
            p=self.invoke(flags); out,err=p.communicate(timeout=5)
            self.assertEqual((p.returncode,out.strip(),err),(2,expected,""))
        self.assertFalse(any(self.spool.iterdir()))

    def test_plan_negative_guards(self):
        original=dict(self.edge)
        for key,value in (("synthetic",False),("allowed_ip","127.0.0.2"),("edge_uid",self.uid),("expires",int(time.time())+300)):
            self.edge=dict(original); self.edge[key]=value; self.write_plans()
            p=self.invoke(); out,err=p.communicate(timeout=5)
            self.assertEqual((p.returncode,out.strip()),(2,"HOLD"),key); self.assertTrue(err.startswith("LOCAL_FIXTURE_GATE:"))
        self.edge=original; self.plan["max_bytes"]=4*1024**2+1; self.write_plans()
        p=self.invoke(); out,err=p.communicate(timeout=5)
        self.assertEqual((p.returncode,out.strip()),(2,"HOLD")); self.assertTrue(err.startswith("LOCAL_FIXTURE_GATE:"))
        self.assertFalse(any(self.spool.iterdir()))

if __name__=="__main__": unittest.main()
