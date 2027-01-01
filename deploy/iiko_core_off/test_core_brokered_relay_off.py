import unittest,tempfile,os
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import core_provider_broker_off as b
import core_provider_perimeter_off as p
import core_combined_sales_brokered_relay_off as relay
@unittest.skipUnless(os.geteuid()==0,"disposable root fixture")
class Relay(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2027,1,2,1,0,tzinfo=timezone.utc);self.key=b"x"*32
        self.central={k:dict(id=str(n)*64,name="/wokker-"+k,image="sha256:"+"a"*64,profile_sha256=str(n+3)*64) for n,k in enumerate(("ledger","collector"),1)}
        self.policy=dict(format="WOKKER_PROVIDER_PERIMETER_V1",standing_policy_sha256="b"*64,account=str(uuid4()),revision=str(uuid4()),credential_fingerprint="c"*64,ledger_identity_sha256="d"*64,protected_paths=["/mnt/wokker-db-secure/iiko-core-reconciled-authority-evidence","/mnt/wokker-db-secure/iiko-ledger-data","/run/wokker-core-provider-broker"],protected_volumes=["iiko-ledger-data","iiko-private-socket"],internal_networks={},central=self.central,provider_calls=False,business_writes=False)
        self.claim=dict(account=self.policy["account"],revision=self.policy["revision"],request=str(uuid4()),owner=str(uuid4()),method=p.PATHS[0],state="claimed",lease_until=(self.now+timedelta(seconds=30)).isoformat(),limited_recorded=False,standing_policy_sha256=self.policy["standing_policy_sha256"])
    def rpc(self,_,sock,req):
        self.assertEqual(req["operation"],"ISSUE_NEXT_CLAIM_TICKET");self.assertNotIn("request",req)
        env=p.evaluate(self.policy,self.central,[],{}, {},self.now);ticket=p.ticket(self.policy,env,self.claim,req["ordinal"],req["nonce"],self.now,self.now+timedelta(seconds=4))
        return dict(version=1,status="ISSUED",claim=self.claim,sealed=p.seal_ticket(ticket,self.key))
    def authorize(self,d,rpc=None,perimeter=None):
        return relay.authorize_stream(b,"/fixture-broker",self.policy,self.policy["standing_policy_sha256"],perimeter or p.sha(self.policy),self.key,d,0,os.geteuid(),os.getegid(),rpc or self.rpc,lambda:self.now)
    def test_exact_ticket_consumed_before_egress_no_replay(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);self.assertTrue(self.authorize(d));self.assertTrue((d/("consumed-"+self.claim["request"]+".json")).exists())
            with self.assertRaises(FileExistsError):self.authorize(d)
    def test_denied_wrong_perimeter_or_modified_ticket_never_consumed(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            with self.assertRaises(ValueError):self.authorize(d,perimeter="f"*64)
            def tamper(*args):
                q=self.rpc(*args);q["sealed"]["ticket"]["method"]=p.PATHS[1];return q
            with self.assertRaises(ValueError):self.authorize(d,rpc=tamper)
            self.assertFalse(list(d.iterdir()))
if __name__=="__main__":unittest.main()
