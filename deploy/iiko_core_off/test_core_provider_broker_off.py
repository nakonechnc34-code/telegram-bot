import unittest,tempfile,os,socket,json
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid4
from copy import deepcopy
import core_provider_broker_off as b
import core_provider_perimeter_off as p
class Broker(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2027,1,2,1,0,tzinfo=timezone.utc)
        central={k:dict(id=str(n)*64,name="/wokker-"+k,image="sha256:"+"a"*64,profile_sha256=str(n+3)*64) for n,k in enumerate(("ledger","collector"),1)}
        self.policy=dict(format="WOKKER_PROVIDER_PERIMETER_V1",standing_policy_sha256="b"*64,account=str(uuid4()),revision=str(uuid4()),credential_fingerprint="c"*64,ledger_identity_sha256="d"*64,protected_paths=["/mnt/wokker-db-secure/iiko-core-reconciled-authority-evidence","/mnt/wokker-db-secure/iiko-ledger-data","/run/wokker-core-provider-broker"],protected_volumes=["iiko-ledger-data","iiko-private-socket"],internal_networks={},central=central,provider_calls=False,business_writes=False)
        self.claim=dict(account=self.policy["account"],revision=self.policy["revision"],request=str(uuid4()),owner=str(uuid4()),method=p.PATHS[0],state="claimed",lease_until=(self.now+timedelta(seconds=30)).isoformat(),limited_recorded=False,standing_policy_sha256=self.policy["standing_policy_sha256"])
        self.req=dict(version=1,operation="ISSUE_PROVIDER_TICKET",request=self.claim["request"],method=p.PATHS[0],ordinal=0,nonce="e"*64)
    @unittest.skipUnless(os.geteuid()==0,"disposable root issuance fixture")
    def test_durable_ticket_issue_and_relay_consumption_once(self):
        outer=self
        class Actual:
            def inspect(self):return p.evaluate(outer.policy,outer.policy["central"],[],{}, {},outer.now)
            def claim(self):return outer.claim
        actual=Actual();key=b"x"*32
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);journal=root/"issued";journal.mkdir(mode=0o700);relay=root/"relay";relay.mkdir(mode=0o700)
            value=b.issue({"perimeter":self.policy},self.req,actual,key,journal,lambda:self.now)
            self.assertEqual(value["status"],"ISSUED")
            f=journal/("issued-"+self.claim["request"]+".json")
            self.assertTrue(f.exists());self.assertEqual(f.stat().st_mode&0o777,0o400)
            self.assertTrue(json.loads(f.read_text())["unknown_until_reconciled"])
            with self.assertRaises(FileExistsError):b.issue({"perimeter":self.policy},self.req,actual,key,journal,lambda:self.now)
            nextreq={k:v for k,v in self.req.items() if k!="request"};nextreq["operation"]="ISSUE_NEXT_CLAIM_TICKET"
            with self.assertRaises(FileExistsError):b.issue({"perimeter":self.policy},nextreq,actual,key,journal,lambda:self.now)
            with self.assertRaises(ValueError):b.issue({"perimeter":self.policy},dict(self.req,request=str(uuid4())),actual,key,journal,lambda:self.now)
            self.assertTrue(b.consume_to_journal(relay,value["sealed"],key,self.claim,p.PATHS[0],self.now,os.geteuid(),os.getegid()))
            with self.assertRaises(FileExistsError):b.consume_to_journal(relay,value["sealed"],key,self.claim,p.PATHS[0],self.now,os.geteuid(),os.getegid())
    @unittest.skipUnless(os.geteuid()==0,"disposable root Unix socket fixture")
    def test_actual_claim_query_is_read_only_exact_identity(self):
        outer=self
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);sock=root/"ledger.sock";listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(listener.close);listener.bind(str(sock));os.chown(sock,999,999);st=sock.lstat()
            # Fake transport captures exact SQL only; NO Docker or DB used.
            identity=dict(database_oid=5,system_identifier="7725413652487463386",socket_path=str(sock),device=st.st_dev,inode=st.st_ino,socket_uid=999)
            self.policy["ledger_identity_sha256"]=p.sha(identity)
            q={"perimeter":self.policy,"ledger_identity":identity}
            class Actual(b.Actual):
                def __init__(self):self.q=q;self.calls=[]
                def cmd(self,*args,**kwargs):self.calls.append(args);return p.enc(outer.claim)+b"\n"
            a=Actual();self.assertEqual(a.claim(),self.claim)
            sql=a.calls[0][-1];self.assertIn("BEGIN READ ONLY;",sql);self.assertIn("ROLLBACK;",sql);self.assertIn(self.policy["credential_fingerprint"],sql);self.assertIn("ledger_limit=1000",sql)
            self.assertNotRegex(sql,r"\b(UPDATE|DELETE|INSERT|CREATE|GRANT|COMMIT)\b")
            q["ledger_identity"]["inode"]+=1
            with self.assertRaises(ValueError):a.claim()
    def test_stable_central_profile_does_not_depend_on_state_or_ui(self):
        row=dict(Id="a"*64,Name="/wokker-core",Image="sha256:"+"b"*64,Config={"User":"10011:10011"},HostConfig={"NetworkMode":"none"},Mounts=[],NetworkSettings={"Networks":{"none":{}}},State={"Running":True})
        prior=b.profile(row);row["State"]["StartedAt"]="irrelevant";self.assertEqual(prior,b.profile(row))
        row["HostConfig"]["NetworkMode"]="host";self.assertNotEqual(prior,b.profile(row))
if __name__=="__main__":unittest.main()
