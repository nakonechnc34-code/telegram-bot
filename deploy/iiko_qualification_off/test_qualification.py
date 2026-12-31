"""Actual PG17 Unix gate + exact #920 adapter and local hostname-verified TLS."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
import json
import os
import pty
import select
import socket
import ssl
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg2
from scripts import check_iiko_sales_access as access
from utils import iiko_shared_admission as admission, iiko_sales
from utils.modular_iiko_collector import mapping_digest
from utils.modular_iiko_kernel import CLOCK
from contract import DB,PATHS,load,digest,UnixStore
from qualifier import qualify,read_owner
import test_modular_iiko_collector_pg17 as old

# Tests run in a disposable no-egress network namespace containing only lo.
SOCKET=os.environ["QUAL_FIXTURE_SOCKET"]
PORT=5432
VALUES={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-key"}
DEPT=old.DEPT
BIND="a"*64
Q="wokker_iiko_admission."

def query(sql,args=()):
    conn=psycopg2.connect(host=SOCKET,port=PORT,dbname=DB,user="postgres")
    try:
        with conn,conn.cursor() as cur:
            cur.execute(sql,args) if args else cur.execute(sql)
            return cur.fetchall() if cur.description else None
    finally:
        conn.close()

@contextmanager
def local_provider(cert,key,mode="ok"):
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert,key)
    factory=old.ThreadingHTTPServer
    def server(*args,**kwargs):
        result=factory(*args,**kwargs)
        result.socket=tls.wrap_socket(result.socket,server_side=True)
        return result
    with patch.object(old,"ThreadingHTTPServer",server):
        provider=old.LocalProvider()
    provider.mode=mode
    original=socket.create_connection
    def connect(address,*args,**kwargs):
        if address==("api-ru.iiko.services",443):
            return original(("127.0.0.1",provider.port),*args,**kwargs)
        raise AssertionError("forbidden network")
    try:
        with patch.object(socket,"create_connection",connect):
            yield provider
    finally:
        provider.close()

def write(path,value):
    raw=value if isinstance(value,bytes) else json.dumps(value,sort_keys=True,separators=(",",":")).encode()
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as file:
        file.write(raw)
    return {"path":str(path),"sha256":digest(raw)}

class Qualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        interfaces={l.split(":")[0].strip() for l in open("/proc/net/dev") if ":" in l}
        assert interfaces=={"lo"}
        assert query("SELECT current_database(),inet_server_addr() IS NULL,current_setting('listen_addresses')")==[(DB,True,"")]
        query("""CREATE ROLE wokker_iiko_gate_owner NOLOGIN NOINHERIT;
            CREATE ROLE wokker_iiko_gate_runtime LOGIN NOINHERIT;
            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            REVOKE CREATE,TEMP ON DATABASE wokker_iiko_qualification FROM PUBLIC;
        """)
        query(Path("gate.sql").read_text())

    def setUp(self):
        query("TRUNCATE "+",".join(Q+x for x in ("attempt","method","account")))
        self.tmp=tempfile.TemporaryDirectory(dir="/dev/shm",prefix="wokker-qual-fixture-")
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.state=self.root/"stage"
        self.state.mkdir(mode=0o700)
        self.cert=self.root/"cert.pem"
        self.key=self.root/"cert.key"
        sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                "-subj","/CN=api-ru.iiko.services","-addext","subjectAltName=DNS:api-ru.iiko.services",
                "-keyout",self.key,"-out",self.cert],stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True)
        self.card=iiko_sales.RestaurantCard("fixture_a","Fixture Point","A1")
        self.account,self.revision=str(uuid4()),str(uuid4())
        self.now=datetime.now(timezone.utc)
        self.expiry=self.now+timedelta(minutes=4)
        self.fp=admission.credential_fingerprint(VALUES,BIND)
        self.company_fp=admission.company_key_fingerprint(VALUES["apiKey"],BIND)
        query("INSERT INTO "+Q+"account(account,revision,active,credential_fingerprint,owner_verified,shared_verified,account_seconds,bucket_seconds,lease_seconds,ledger_limit) VALUES(%s,%s,true,%s,true,true,1,1,30,1000)",
              (self.account,self.revision,self.fp))
        for b in ("auth","dictionary","metadata","olap"):
            query("INSERT INTO "+Q+"method(account,bucket) VALUES(%s,%s)",(self.account,b))

    def arm(self,*,department=DEPT,change=None,wrong_ca=False):
        ca=self.cert
        if wrong_ca:
            ca=self.root/"other.pem"
            sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-subj","/CN=api-ru.iiko.services","-addext","subjectAltName=DNS:api-ru.iiko.services",
                    "-keyout",self.root/"other.key","-out",ca],stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True)
        common=dict(checked_at=self.now.isoformat(),expires_at=self.expiry.isoformat(),
                    account=self.account,revision=self.revision)
        binding=write(self.root/"binding",BIND.encode())
        cut=dict(common,legacy_deploy_sha="1"*40,replica_actual=0,replica_desired=0,integration_disconnected=True,
                 all_callers_fenced=True,inflight_zero=True,quiet_since=(self.now-timedelta(minutes=11)).isoformat(),
                 max_inflight_seconds=300,fence_until=self.expiry.isoformat(),evidence_sha256="1"*64)
        authority=dict(common,mapping=mapping_digest(self.card),department=department,mapping_frozen=True,
                       active_not_office=True,company_owner=True,app_authorized=True,credential_fingerprint=self.fp,
                       company_fingerprint=self.company_fp,binding_sha256=binding["sha256"],evidence_sha256="2"*64)
        provider=dict(common,origin=access.ORIGIN,official_source_verified=True,exact_paths=list(PATHS),max_calls=6,
                      account_seconds=1,bucket_seconds=1,lease_seconds=30,ledger_limit=1000,
                      ca_path=str(ca),ca_sha256=digest(ca.read_bytes()),evidence_sha256="3"*64)
        meta=(Path(SOCKET)/f".s.PGSQL.{PORT}").lstat()
        db_oid=query("SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0]
        gate=dict(common,dedicated_cluster=True,peer_only=True,no_tcp=True,database=DB,socket_dir=SOCKET,
                  port=PORT,device=meta.st_dev,inode=meta.st_ino,owner_uid=meta.st_uid,
                  database_oid=db_oid,evidence_sha256="4"*64)
        sources=dict(cutover=cut,authority=authority,provider=provider,gate=gate)
        if change:
            name,key,value=change
            sources[name][key]=value
        receipts={k:write(self.root/(k+".json"),v) for k,v in sources.items()}
        consent=dict(common,**{k+"_sha":v["sha256"] for k,v in receipts.items()},
                     one_shot=True,approved=True,trusted_tty=True,no_screen_recording=True)
        manifest=dict(version=1,mode="single_point_two_dates_stage_only",account=self.account,revision=self.revision,
             card=dict(key=self.card.restaurant_key,name=self.card.name,code=self.card.code,digest=mapping_digest(self.card)),
             department=department,dates=[(self.now.astimezone(CLOCK).date()-timedelta(days=n)).isoformat() for n in (1,0)],
             expires_at=self.expiry.isoformat(),**receipts,consent=write(self.root/"consent.json",consent),
             binding=binding,state_dir=str(self.state))
        manifest=write(self.root/"arm.json",manifest)
        return manifest["path"],manifest["sha256"]

    def attempts(self):
        return query("SELECT method,state FROM "+Q+"attempt ORDER BY method,state")

    def no_stage(self):
        self.assertFalse((self.state/"candidate.json").exists())

    def test_complete_real_gate_and_tls(self):
        a=load(*self.arm())
        with local_provider(self.cert,self.key) as p:
            sha=qualify(a,dict(VALUES))
            self.assertEqual(p.calls,list(PATHS))
            self.assertFalse(p.bad_request)
        data=(self.state/"candidate.json").read_bytes()
        self.assertEqual(sha,digest(data))
        doc=json.loads(data)
        self.assertEqual(doc["format"],"STAGED_ONLY_NOT_PUBLISHED")
        self.assertEqual(set(doc["days"]),{d.isoformat() for d in a.days})
        for row in doc["days"].values():
            self.assertEqual(sum(float(r["amount"]) for r in row["rows"]),123.4)
        self.assertFalse(any(v.encode() in data for v in VALUES.values()))
        self.assertEqual(len(self.attempts()),6)
        self.assertTrue(all(state=="complete" for _,state in self.attempts()))
        with self.assertRaises(Exception):
            qualify(a,dict(VALUES))
        self.assertEqual(len(self.attempts()),6)

    def test_wrong_credential_zero_requests(self):
        a=load(*self.arm())
        with local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            qualify(a,dict(VALUES,apiKey="different-fixture-key"))
        self.assertEqual(p.calls,[])
        self.assertEqual(self.attempts(),[])
        self.no_stage()

    def test_expired_or_modified_receipt(self):
        path,pin=self.arm()
        with self.assertRaises(Exception):
            load(path,pin,now=self.now+timedelta(minutes=6))
        with (self.root/"authority.json").open("ab") as file:
            file.write(b"\n")
        with self.assertRaises(Exception):
            load(path,pin)
        self.assertEqual(self.attempts(),[])

    def test_old_replica_not_fenced(self):
        with self.assertRaises(Exception):
            load(*self.arm(change=("cutover","replica_actual",1)))
        self.assertEqual(self.attempts(),[])

    def test_inflight_not_zero(self):
        with self.assertRaises(Exception):
            load(*self.arm(change=("cutover","inflight_zero",False)))
        self.assertEqual(self.attempts(),[])

    def test_unqualified_provider_quota(self):
        with self.assertRaises(Exception):
            load(*self.arm(change=("provider","max_calls",7)))
        self.assertEqual(self.attempts(),[])

    def test_mapped_department_mismatch_no_olap(self):
        a=load(*self.arm(department=str(uuid4())))
        with local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            qualify(a,dict(VALUES))
        self.assertEqual(p.calls,list(PATHS[:3]))
        self.no_stage()

    def test_rate_limit_retained_no_retry(self):
        a=load(*self.arm())
        with local_provider(self.cert,self.key,"limited") as p, self.assertRaises(Exception):
            qualify(a,dict(VALUES))
        self.assertEqual(p.calls,list(PATHS[:4]))
        self.assertTrue(query("SELECT not_before>clock_timestamp()+interval '29 minutes' FROM "+Q+"account")[0][0])
        self.assertIn((PATHS[3],"limited"),self.attempts())
        self.no_stage()

    def test_meta503_no_fallback(self):
        a=load(*self.arm())
        with local_provider(self.cert,self.key,"meta503") as p, self.assertRaises(Exception):
            qualify(a,dict(VALUES))
        self.assertEqual(p.calls,list(PATHS[:3]))
        self.no_stage()

    def test_unverified_partial_no_stage(self):
        a=load(*self.arm())
        with local_provider(self.cert,self.key,"partial") as p, self.assertRaises(Exception):
            qualify(a,dict(VALUES))
        self.assertEqual(p.calls[:4],list(PATHS[:4]))
        self.assertLessEqual(len(p.calls),6)
        self.no_stage()

    def test_bad_ca_holds_unknown(self):
        a=load(*self.arm(wrong_ca=True))
        with local_provider(self.cert,self.key) as p, self.assertRaises(Exception):
            qualify(a,dict(VALUES))
        self.assertEqual(p.calls,[])
        self.assertEqual(self.attempts(),[(PATHS[0],"uncertain")])
        self.assertTrue(query("SELECT held FROM "+Q+"account")[0][0])
        self.no_stage()

    def test_inactive_gate_no_provider(self):
        a=load(*self.arm())
        query("UPDATE "+Q+"account SET active=false")
        with self.assertRaises(Exception):
            UnixStore(a).preflight()
        self.assertEqual(self.attempts(),[])

    def test_second_batch_denied(self):
        a=load(*self.arm())
        with UnixStore(a).batch():
            with self.assertRaises(Exception):
                with UnixStore(a).batch():
                    self.fail("second collector")
        self.assertEqual(self.attempts(),[])

    def test_native_tty_hidden_input_only(self):
        # Actual PTY: no provider or DB action, synthetic input only.
        pid,master=pty.fork()
        if pid==0:
            try:
                result=read_owner()
                print("TTY_OK" if result==VALUES else "TTY_HOLD",flush=True)
                os._exit(0 if result==VALUES else 1)
            except BaseException:
                os._exit(78)
        received=b""
        try:
            for field,_ in access.CREDENTIALS:
                prompt=(field+" (hidden): ").encode()
                for _ in range(100):
                    if prompt in received:
                        break
                    if select.select([master],[],[],0.1)[0]:
                        received+=os.read(master,4096)
                else:
                    self.fail("no native prompt")
                os.write(master,VALUES[field].encode()+b"\n")
            for _ in range(100):
                if b"TTY_OK" in received:
                    break
                if select.select([master],[],[],0.1)[0]:
                    try:received+=os.read(master,4096)
                    except OSError:break
            self.assertIn(b"TTY_OK",received)
            self.assertFalse(any(v.encode() in received for v in VALUES.values()))
        finally:
            os.close(master)
            _,status=os.waitpid(pid,0)
            self.assertEqual(os.waitstatus_to_exitcode(status),0)

if __name__=="__main__":
    unittest.main()
