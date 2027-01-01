"""Portal coexistence policy, unknown containers and exact pins."""
import json,tempfile,unittest
from datetime import datetime,timezone,timedelta
from pathlib import Path
from copy import deepcopy
import core_standing_coexist as c
class Coexist(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.vault=str(Path(self.tmp.name)/"vault");self.mount=str(Path(self.tmp.name)/"portal");Path(self.vault).mkdir();Path(self.mount).mkdir()
        self.id="a"*64;self.image="sha256:"+"b"*64;self.name="/wokker-native-pilot"
        self.row=dict(Id=self.id,Image=self.image,Name=self.name,Config=dict(User="10011:10011",Env=["PATH=/usr/bin","APP_MODE=OFF"]),
          HostConfig=dict(NetworkMode="none",ReadonlyRootfs=True,Privileged=False,PortBindings={},CapAdd=None,CapDrop=["ALL"],
              SecurityOpt=["no-new-privileges:true"],RestartPolicy={"Name":"no"}),Mounts=[dict(Type="bind",Source=self.mount,Destination="/portal",RW=False)],
          NetworkSettings={"Networks":{"none":{}}})
        self.rec=c.profile(self.row,self.vault,self.id,self.image,self.name)
    def test_exact_pins_and_unknown_guard(self):
        ledger="d"*64;worker="e"*64;other="f"*64
        rows={self.id:self.row,ledger:dict(Id=ledger,HostConfig=self.row["HostConfig"]),
              worker:dict(Id=worker,Image="sha256:"+"c"*64,Name="/collector",HostConfig=self.row["HostConfig"])}
        visible={self.id}
        def docker(*a):
            if a[0]=="ps":return ("\n".join(sorted(visible))+"\n").encode()
            return json.dumps([rows[a[1]]]).encode()
        g=c.Guard(self.vault,{self.id:self.rec});self.assertTrue(g(docker))
        visible.add(ledger);self.assertTrue(g(docker,{ledger}))
        visible.add(worker);self.assertTrue(g(docker,{ledger},("/collector","sha256:"+"c"*64)))
        visible.add(other)
        with self.assertRaises(ValueError):g(docker,{ledger},("/collector","sha256:"+"c"*64))
        visible.remove(other);rows[self.id]["Config"]["Env"].append("MUTATION=1")
        with self.assertRaises(ValueError):g(docker,{ledger},("/collector","sha256:"+"c"*64))
    def test_provider_and_escape_rejected(self):
        cases=[]
        for key,value in (("NetworkMode","bridge"),("Privileged",True),("ReadonlyRootfs",False),("CapAdd",["SYS_ADMIN"]),("PortBindings",{"80/tcp":[]}),("PidMode","host")):
            row=deepcopy(self.row);row["HostConfig"][key]=value;cases.append(row)
        row=deepcopy(self.row);row["Config"]["Env"].append("IIKO_API_KEY=fixture");cases.append(row)
        row=deepcopy(self.row);row["Config"]["User"]="0";cases.append(row)
        for src in (self.vault,"/","/var/run/docker.sock","/mnt","/proc","/dev/shm/wokker-core-egress"):
            row=deepcopy(self.row);row["Mounts"][0]["Source"]=src;cases.append(row)
        for row in cases:
            with self.assertRaises((ValueError,FileNotFoundError)):c.profile(row,self.vault,self.id,self.image,self.name)
    def test_owner_bound_proof(self):
        t=datetime.now(timezone.utc);exp=t+timedelta(hours=1);scope="c"*64;owner="d"*64
        doc=dict(version=1,action="CORE_COEXIST_NATIVE_PORTAL_ONLY",checked_at=t.isoformat(),expires_at=exp.isoformat(),scope_sha256=scope,owner_sha256=owner,containers=[self.rec])
        self.assertEqual(c.validate_proof(doc,scope,owner,exp,t),{self.id:self.rec})
        for d in (dict(doc,owner_sha256="e"*64),dict(doc,expires_at=(exp+timedelta(seconds=1)).isoformat()),dict(doc,containers=[self.rec,self.rec])):
            with self.assertRaises(ValueError):c.validate_proof(d,scope,owner,exp,t)
if __name__=="__main__":unittest.main()
