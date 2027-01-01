import unittest
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from uuid import uuid4
import core_provider_perimeter_off as p
class Perimeter(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2027,1,2,1,0,tzinfo=timezone.utc)
        self.central={k:dict(id=str(n)*64,name="/wokker-"+k,image="sha256:"+"a"*64,profile_sha256=str(n+3)*64) for n,k in enumerate(("ledger","collector"),1)}
        self.policy=dict(format="WOKKER_PROVIDER_PERIMETER_V1",standing_policy_sha256="b"*64,account=str(uuid4()),revision=str(uuid4()),credential_fingerprint="c"*64,ledger_identity_sha256="d"*64,protected_paths=["/mnt/wokker-db-secure/iiko-core-reconciled-authority-evidence","/mnt/wokker-db-secure/iiko-ledger-data","/dev/shm/wokker-core-egress"],protected_volumes=["iiko-ledger-data","iiko-private-socket"],internal_networks={"wokker-modules-internal":"e"*64},central=self.central,provider_calls=False,business_writes=False)
        self.networks={"wokker-modules-internal":dict(internal=True,provider_egress_denied=True,firewall_sha256="e"*64,driver="bridge",scope="local")}
        self.row=dict(Id="f"*64,Name="/sales-module",Config=dict(User="10008:11008",Env=["PATH=/usr/bin","APP_MODE=READ_ONLY"]),HostConfig=dict(Privileged=False,ReadonlyRootfs=True,CapDrop=["ALL"],SecurityOpt=["no-new-privileges:true"],NetworkMode="none",PortBindings={}),Mounts=[dict(Type="bind",Source="/mnt/wokker-db-secure/sales-core-normalized-reader-v1",Destination="/sales-core-normalized-reader",RW=False),dict(Type="bind",Source="/run/wokker-sales-full-reader",Destination="/run/wokker-sales-full-reader",RW=True)],NetworkSettings=dict(Networks={"none":{}}))
    def evaluate(self,rows,volumes=None,networks=None,now=None):
        return p.evaluate(self.policy,self.central,rows,volumes or {},self.networks if networks is None else networks,now or self.now)
    def test_module_add_remove_restart_does_not_change_provider_authority(self):
        alone=self.evaluate([]);with_sales=self.evaluate([self.row])
        control=deepcopy(self.row);control["Id"]="3"*64;control["Name"]="/control-module";control["Config"]["User"]="10020:11020";control["Mounts"]=[dict(Type="bind",Source="/mnt/wokker-db-secure/control-only",Destination="/control",RW=False)]
        control["HostConfig"]["NetworkMode"]="wokker-modules-internal";control["NetworkSettings"]["Networks"]={"wokker-modules-internal":{}}
        self.assertEqual(alone,with_sales);self.assertEqual(alone,self.evaluate([self.row,control]));self.assertEqual(alone,self.evaluate([control]))
        changed=deepcopy(self.row);changed["Id"]="9"*64;changed["Name"]="/sales-restarted";self.assertEqual(alone,self.evaluate([changed]))
    def test_denies_protected_parent_child_volume_device_and_privilege(self):
        cases=[]
        for src in ("/","/mnt","/mnt/wokker-db-secure","/mnt/wokker-db-secure/iiko-ledger-data","/mnt/wokker-db-secure/iiko-core-reconciled-authority-evidence/secret","/dev/shm","/dev/shm/wokker-core-egress/socket","/var/run/docker.sock"):
            q=deepcopy(self.row);q["Mounts"][0]["Source"]=src;cases.append(q)
        for k,v in (("Privileged",True),("ReadonlyRootfs",False),("CapAdd",["SYS_ADMIN"]),("NetworkMode","host"),("PidMode","host"),("GroupAdd",["10011"]),("PortBindings",{"80/tcp":[{}]})):
            q=deepcopy(self.row);q["HostConfig"][k]=v;cases.append(q)
        q=deepcopy(self.row);q["Config"]["User"]="10011:11008";cases.append(q)
        q=deepcopy(self.row);q["Config"]["Env"].append("IIKO_API_KEY=fixture");cases.append(q)
        for q in cases:
            with self.assertRaises((ValueError,KeyError)):self.evaluate([q])
        q=deepcopy(self.row);q["Mounts"][0].update(Type="volume",Name="alias")
        with self.assertRaises(ValueError):self.evaluate([q],{"alias":dict(driver="local",scope="local",device="/mnt/wokker-db-secure/iiko-ledger-data")})
    def test_internal_network_requires_exact_egress_firewall_proof(self):
        q=deepcopy(self.row);q["HostConfig"]["NetworkMode"]="wokker-modules-internal";q["NetworkSettings"]["Networks"]={"wokker-modules-internal":{}}
        self.assertTrue(self.evaluate([q])["safe"]);net=deepcopy(self.networks);net["wokker-modules-internal"]["provider_egress_denied"]=False
        with self.assertRaises(ValueError):self.evaluate([q],networks=net)
    def test_exact_central_identity_cannot_change(self):
        c=deepcopy(self.central);c["collector"]["profile_sha256"]="9"*64
        with self.assertRaises(ValueError):p.evaluate(self.policy,c,[],{},self.networks,self.now)
    def test_one_use_signed_fresh_claim_ticket_no_retry(self):
        env=self.evaluate([self.row])
        claim=dict(account=self.policy["account"],revision=self.policy["revision"],request=str(uuid4()),owner=str(uuid4()),method=p.PATHS[0],state="claimed",lease_until=(self.now+timedelta(seconds=30)).isoformat(),limited_recorded=False,standing_policy_sha256=self.policy["standing_policy_sha256"])
        q=p.ticket(self.policy,env,claim,0,"f"*64,self.now,self.now+timedelta(seconds=4));key=b"x"*32;sealed=p.seal_ticket(q,key);seen=set()
        self.assertTrue(p.consume(sealed,key,seen,self.now,claim,p.PATHS[0]))
        with self.assertRaises(ValueError):p.consume(sealed,key,seen,self.now,claim,p.PATHS[0])
        with self.assertRaises(ValueError):p.consume(sealed,b"y"*32,set(),self.now,claim,p.PATHS[0])
        with self.assertRaises(ValueError):p.consume(sealed,key,set(),self.now+timedelta(seconds=5),claim,p.PATHS[0])
        with self.assertRaises(ValueError):p.ticket(self.policy,env,claim,1,"f"*64,self.now,self.now+timedelta(seconds=4))
        with self.assertRaises(ValueError):p.ticket(self.policy,env,claim,0,"f"*64,self.now+timedelta(seconds=3),self.now+timedelta(seconds=7))
if __name__=="__main__":unittest.main()
