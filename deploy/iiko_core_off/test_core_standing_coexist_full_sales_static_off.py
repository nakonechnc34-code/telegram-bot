"""Portal coexistence policy, unknown containers and exact pins."""
import json,tempfile,unittest,os,stat,socket,hashlib
from unittest.mock import patch
from types import SimpleNamespace
from datetime import datetime,timezone,timedelta
from pathlib import Path
from copy import deepcopy
import core_standing_coexist_full_sales_static_off as c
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

    def test_public_exact_socket_and_mount_profile(self):
        row=deepcopy(self.row);row["Name"]=c.PUBLIC_NAME;row["Config"]["User"]="19001:19001";row["State"]={"Running":True}
        row["HostConfig"]["AutoRemove"]=True;row["HostConfig"]["Tmpfs"]={"/tmp":"rw,noexec,nosuid,nodev,size=16m"}
        row["Mounts"]=[dict(Type="bind",Source=(dst if dst in ("/mnt/wokker-db-secure/socket",str(c.PUBLIC_SOCKET_DIR)) else self.mount),Destination=dst,RW=rw) for dst,rw in c.PUBLIC_MOUNTS.items()]
        with patch.object(c,"public_socket_proof",return_value={"fixture":"pinned"}):
            rec=c.profile(row,self.vault,self.id,self.image,c.PUBLIC_NAME)
            self.assertEqual(rec["name"],c.PUBLIC_NAME)
            altered=deepcopy(row);altered["Mounts"][-1]["Source"]="/run/unreviewed"
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,c.PUBLIC_NAME)
            altered=deepcopy(row);altered["Name"]="/ordinary"
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,"/ordinary")
    def test_public_socket_proof_exact_acl_and_scope(self):
        base=Path(self.tmp.name);rd=base/"receipt";rd.mkdir();sd=base/"public";sd.mkdir()
        t=datetime.now(timezone.utc);proxy=29001
        doc=dict(format="WOKKER_OWNER_PUBLIC_BROWSER_PILOT_V1",mode="OWNER_LOGIN_ONLY_PUBLIC_HTTPS",
                 runtime_uid=19001,runtime_gid=19001,public_ingress=True,sales_public=False,module_writes=False,
                 created_at=(t-timedelta(minutes=1)).isoformat(),expires_at=(t+timedelta(minutes=5)).isoformat(),
                 public_approval_pin="c"*64,proxy_uid=proxy)
        raw=json.dumps(doc).encode();(rd/"public.json").write_bytes(raw)
        sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(sock.close);sock.bind(str(sd/"portal.sock"))
        mount_map=dict(c.PUBLIC_MOUNTS);del mount_map[str(c.PUBLIC_SOCKET_DIR)];mount_map[str(sd)]=True
        mounts=[dict(type="bind",source=(str(rd) if dst=="/run/wokker-public-receipt" else dst),destination=dst,rw=rw) for dst,rw in mount_map.items()]
        real_lstat=Path.lstat
        def meta(path):
            q=str(path);st=real_lstat(path)
            if path==rd:return SimpleNamespace(st_mode=stat.S_IFDIR|0o750,st_uid=0,st_gid=19001)
            if path==sd:return SimpleNamespace(st_mode=stat.S_IFDIR|0o710,st_uid=19001,st_gid=19001,st_dev=st.st_dev,st_ino=st.st_ino)
            if path==sd/"portal.sock":return SimpleNamespace(st_mode=stat.S_IFSOCK|0o660,st_uid=19001,st_gid=19001,st_dev=st.st_dev,st_ino=st.st_ino)
            return st
        with patch.object(c,"PUBLIC_SOCKET_DIR",sd),patch.object(c,"PUBLIC_MOUNTS",mount_map),patch.object(Path,"lstat",meta),\
             patch.object(c.os,"fstat",return_value=SimpleNamespace(st_mode=stat.S_IFREG|0o440,st_uid=0,st_gid=19001,st_nlink=1,st_size=len(raw))),\
             patch.object(c.os,"getxattr",side_effect=lambda path,*_:c.acl(proxy,7,1) if path==sd else c.acl(proxy,6,6)):
            proof=c.public_socket_proof(mounts);self.assertEqual(len(proof["acl_sha256"]),64)
        with patch.object(c,"PUBLIC_SOCKET_DIR",sd),patch.object(c,"PUBLIC_MOUNTS",mount_map),patch.object(Path,"lstat",meta),\
             patch.object(c.os,"fstat",return_value=SimpleNamespace(st_mode=stat.S_IFREG|0o440,st_uid=0,st_gid=19001,st_nlink=1,st_size=len(raw))),\
             patch.object(c.os,"getxattr",return_value=b"wrong"):
            with self.assertRaises(ValueError):c.public_socket_proof(mounts)
    def test_public_exact_retirement_once_only(self):
        public=dict(self.rec,name=c.PUBLIC_NAME);row=deepcopy(self.row);row["Name"]=c.PUBLIC_NAME;row["State"]={"Running":True};row["HostConfig"]["AutoRemove"]=True
        visible={self.id}
        def docker(*a):
            if a[0]=="ps":return ("\n".join(sorted(visible))+("\n" if visible else "")).encode()
            return json.dumps([row]).encode()
        with patch.object(c,"profile",return_value=public):
            g=c.Guard(self.vault,{self.id:public});self.assertTrue(g(docker))
            visible.clear()
            with self.assertRaises(ValueError):g(docker)
            visible.add(self.id);g.allow_public_retirement();self.assertTrue(g(docker))
            visible.clear();self.assertTrue(g(docker))
            visible.add(self.id)
            with self.assertRaises(ValueError):g(docker)

    def test_employee_exact_profile_never_other_run_mount(self):
        row=deepcopy(self.row);row["Name"]=c.EMPLOYEE_NAME;row["Config"]["User"]="19002:19002";row["State"]={"Running":True}
        row["HostConfig"]["AutoRemove"]=True;row["HostConfig"]["Tmpfs"]={"/tmp":"rw,noexec,nosuid,nodev,size=16m"}
        row["Mounts"]=[dict(Type="bind",Source=(dst if dst in ("/mnt/wokker-db-secure/socket",str(c.EMPLOYEE_SOCKET_DIR)) else self.mount),Destination=dst,RW=rw) for dst,rw in c.EMPLOYEE_MOUNTS.items()]
        with patch.object(c,"employee_socket_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.EMPLOYEE_NAME)["name"],c.EMPLOYEE_NAME)
            altered=deepcopy(row);altered["Config"]["User"]="19001:19001"
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
            altered=deepcopy(row);altered["Mounts"][-1]["Source"]="/run/unreviewed"
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
    def test_employee_applied_proof_does_not_read_secret_receipt(self):
        base=Path(self.tmp.name);out=base/"out";out.mkdir();rd=out/"public-receipt";rd.mkdir();sd=base/"employee";sd.mkdir()
        secret=rd/"public.json";secret.write_text("DO_NOT_READ")
        sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(sock.close);sock.bind(str(sd/"portal.sock"))
        t=datetime.now(timezone.utc);proxy=29002;sockmeta=(sd/"portal.sock").lstat()
        applied=dict(format="WOKKER_EMPLOYEE_PUBLIC_BROWSER_APPLIED_V1",plan_pin="a"*64,approval_pin="b"*64,image_id=self.image,
           expires_at=(t+timedelta(minutes=5)).isoformat(),public_scope="EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES",
           peer_receipt_sha256="c"*64,public_receipt_sha256="d"*64,socket_device=sockmeta.st_dev,socket_inode=sockmeta.st_ino)
        runtime=b"fixture-source";guard=b"fixture-guard";read=[]
        def root_public(path,mode,*_):
            path=Path(path);read.append(path)
            if path==out/"applied.json":return json.dumps(applied).encode()
            if path==out/"runtime.py":return runtime
            if path==out/"guard.py":return guard
            self.fail("unexpected read including secret")
        mount_map=dict(c.EMPLOYEE_MOUNTS);del mount_map[str(c.EMPLOYEE_SOCKET_DIR)];mount_map[str(sd)]=True
        src={"/run/wokker-employee-receipt":str(rd),"/run/public_employee_runtime.py":str(out/"runtime.py"),"/run/public_proxy_guard_off.py":str(out/"guard.py")}
        mounts=[dict(type="bind",source=src.get(dst,dst),destination=dst,rw=rw) for dst,rw in mount_map.items()]
        real_lstat=Path.lstat
        def meta(path):
            st=real_lstat(path)
            if path==out:return SimpleNamespace(st_mode=stat.S_IFDIR|0o700,st_uid=0)
            if path==rd:return SimpleNamespace(st_mode=stat.S_IFDIR|0o750,st_uid=0,st_gid=19002)
            if path==secret:return SimpleNamespace(st_mode=stat.S_IFREG|0o440,st_uid=0,st_gid=19002,st_nlink=1,st_size=st.st_size,st_dev=st.st_dev,st_ino=st.st_ino,st_mtime_ns=st.st_mtime_ns)
            if path==sd:return SimpleNamespace(st_mode=stat.S_IFDIR|0o710,st_uid=19002,st_gid=19002,st_dev=st.st_dev,st_ino=st.st_ino)
            if path==sd/"portal.sock":return SimpleNamespace(st_mode=stat.S_IFSOCK|0o660,st_uid=19002,st_gid=19002,st_dev=st.st_dev,st_ino=st.st_ino)
            return st
        with patch.object(c,"EMPLOYEE_SOCKET_DIR",sd),patch.object(c,"EMPLOYEE_MOUNTS",mount_map),patch.object(Path,"lstat",meta),\
             patch.object(c,"read_root_public",side_effect=root_public),patch.object(c,"EMPLOYEE_RUNTIME_SHA",hashlib.sha256(runtime).hexdigest()),patch.object(c,"EMPLOYEE_GUARD_SHA",hashlib.sha256(guard).hexdigest()),\
             patch.object(c.os,"getxattr",side_effect=lambda path,*_:c.acl(proxy,7,1) if path==sd else c.acl(proxy,6,6)):
            proof=c.employee_socket_proof(mounts,self.image);self.assertEqual(proof["receipt_digest_from_applied"],"d"*64)
            self.assertNotIn(secret,read)
            applied["public_scope"]="SALES_PUBLIC"
            with self.assertRaises(ValueError):c.employee_socket_proof(mounts,self.image)
    def test_only_one_public_profile_per_standing_scope(self):
        t=datetime.now(timezone.utc);exp=t+timedelta(hours=1);scope="c"*64;owner="d"*64
        a=dict(self.rec,name=c.PUBLIC_NAME);b=dict(self.rec,name=c.EMPLOYEE_NAME,id="e"*64)
        doc=dict(version=1,action="CORE_COEXIST_NATIVE_PORTAL_ONLY",checked_at=t.isoformat(),expires_at=exp.isoformat(),scope_sha256=scope,owner_sha256=owner,containers=[a,b])
        with self.assertRaises(ValueError):c.validate_proof(doc,scope,owner,exp,t)

    def test_durable_exact_profile_has_no_other_run_exception(self):
        row=deepcopy(self.row);row["Name"]=c.EMPLOYEE_NAME;row["Config"]["User"]="19002:19002";row["State"]={"Running":True}
        row["HostConfig"]["AutoRemove"]=True;row["HostConfig"]["Tmpfs"]={"/tmp":"rw,noexec,nosuid,nodev,size=16m"}
        src={"/run/wokker-employee-receipt":str(c.DURABLE_RUN),**{dst:str(c.DURABLE_STATE/name) for dst,(name,_) in c.DURABLE_FILES.items()}}
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in c.DURABLE_MOUNTS.items()]
        with patch.object(c,"durable_employee_socket_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.EMPLOYEE_NAME)["name"],c.EMPLOYEE_NAME)
            altered=deepcopy(row);next(x for x in altered["Mounts"] if x["Destination"]=="/run/wokker-employee-receipt")["Source"]="/run/unreviewed"
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
            altered=deepcopy(row);next(x for x in altered["Mounts"] if x["Destination"]=="/run/wokker-employee-receipt")["RW"]=True
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
    def test_durable_state_ready_proof_never_reads_either_secret(self):
        base=Path(self.tmp.name);state=base/"durable";run=base/"run";sd=base/"socket"
        for p in (state,run,sd):p.mkdir()
        secret=run/"public.json";historic=state/"pilot-public.json";secret.write_text("DO_NOT_READ");historic.write_text("DO_NOT_READ_EITHER")
        sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(sock.close);sock.bind(str(sd/"portal.sock"))
        sm=(sd/"portal.sock").lstat();t=datetime.now(timezone.utc);proxy=29002
        source=b"fixture-source";sp=hashlib.sha256(source).hexdigest();files={dst:(name,sp) for dst,(name,_) in c.DURABLE_FILES.items()}
        overlays={name:sp for name in c.DURABLE_OVERLAYS}
        unit=base/"unit.service"
        plan=dict(format="WOKKER_EMPLOYEE_DURABLE_ENTRY_REVIEW_V1",scope="DURABLE_EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES",image_id=self.image,
           operator_sha256=sp,unit_sha256=sp,runtime_source_sha256=sp,guard_source_sha256=sp,overlay_source_sha256=overlays,
           owner_attested_successful_employee_login=True,session_continuity=True,sales_public=False,module_writes=False)
        pp=hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        state_doc=dict(format="WOKKER_EMPLOYEE_DURABLE_ENTRY_STATE_V1",plan=plan,plan_pin=pp,approval_pin="c"*64)
        applied=dict(format="WOKKER_EMPLOYEE_DURABLE_ENTRY_APPLIED_V1",plan_pin=pp,session_continuity_preserved=True,sales_public=False,module_writes=False,checked_at=t.isoformat())
        ready=dict(plan_pin=pp,container_id=self.id,socket_device=sm.st_dev,socket_inode=sm.st_ino)
        read=[]
        def root_public(path,mode,*_):
            path=Path(path);read.append(path)
            if path==state/"state.json":return json.dumps(state_doc).encode()
            if path==state/"applied.json":return json.dumps(applied).encode()
            if path==run/"ready.json":return json.dumps(ready).encode()
            if path==state/"employee_durable_operator.py" or path==unit or path in {state/name for name,_ in files.values()}:return source
            self.fail("unexpected read including secret")
        mount_map=dict(c.DURABLE_MOUNTS);del mount_map[str(c.EMPLOYEE_SOCKET_DIR)];mount_map[str(sd)]=True
        src={"/run/wokker-employee-receipt":str(run),**{dst:str(state/name) for dst,(name,_) in files.items()}}
        mounts=[dict(type="bind",source=src.get(dst,dst),destination=dst,rw=rw) for dst,rw in mount_map.items()]
        real_lstat=Path.lstat
        def meta(path):
            st=real_lstat(path)
            if path==state:return SimpleNamespace(st_mode=stat.S_IFDIR|0o700,st_uid=0)
            if path==run:return SimpleNamespace(st_mode=stat.S_IFDIR|0o750,st_uid=0,st_gid=19002)
            if path==secret:return SimpleNamespace(st_mode=stat.S_IFREG|0o440,st_uid=0,st_gid=19002,st_nlink=1,st_size=st.st_size,st_dev=st.st_dev,st_ino=st.st_ino,st_mtime_ns=st.st_mtime_ns)
            if path==sd:return SimpleNamespace(st_mode=stat.S_IFDIR|0o710,st_uid=19002,st_gid=19002,st_dev=st.st_dev,st_ino=st.st_ino)
            if path==sd/"portal.sock":return SimpleNamespace(st_mode=stat.S_IFSOCK|0o660,st_uid=19002,st_gid=19002,st_dev=st.st_dev,st_ino=st.st_ino)
            return st
        with patch.object(c,"DURABLE_STATE",state),patch.object(c,"DURABLE_RUN",run),patch.object(c,"DURABLE_UNIT",unit),patch.object(c,"EMPLOYEE_SOCKET_DIR",sd),patch.object(c,"DURABLE_MOUNTS",mount_map),patch.object(c,"DURABLE_FILES",files),patch.object(c,"DURABLE_OVERLAYS",overlays),\
             patch.object(c,"DURABLE_OPERATOR_SHA",sp),patch.object(c,"DURABLE_UNIT_SHA",sp),patch.object(c,"DURABLE_RUNTIME_SHA",sp),patch.object(c,"DURABLE_GUARD_SHA",sp),patch.object(Path,"lstat",meta),\
             patch.object(c,"read_root_public",side_effect=root_public),patch.object(c.os,"getxattr",side_effect=lambda path,*_:c.acl(proxy,7,1) if path==sd else c.acl(proxy,6,6)):
            proof=c.durable_employee_socket_proof(mounts,self.image,self.id);self.assertEqual(len(proof["ready_sha256"]),64)
            self.assertNotIn(secret,read);self.assertNotIn(historic,read)
            ready["container_id"]="e"*64
            with self.assertRaises(ValueError):c.durable_employee_socket_proof(mounts,self.image,self.id)

    def test_sales_exact_profile_has_no_other_run_exception(self):
        row=deepcopy(self.row);row["Name"]=c.EMPLOYEE_NAME;row["Config"]["User"]="19002:19002";row["State"]={"Running":True}
        row["HostConfig"]["AutoRemove"]=True;row["HostConfig"]["Tmpfs"]={"/tmp":"rw,noexec,nosuid,nodev,size=16m"}
        src={"/run/wokker-employee-sales-receipt":str(c.SALES_RUN),**{dst:str(c.DURABLE_STATE/name) for dst,(name,_) in c.SALES_BASE_FILES.items()},
             **{dst:str(c.SALES_STATE/name) for dst,name in c.SALES_NEW_FILES.items()}}
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in c.SALES_MOUNTS.items()]
        with patch.object(c,"sales_employee_socket_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(len(row["Mounts"]),15);self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.EMPLOYEE_NAME)["name"],c.EMPLOYEE_NAME)
            altered=deepcopy(row);next(x for x in altered["Mounts"] if x["Destination"]=="/run/wokker-employee-sales-receipt")["Source"]="/run/unreviewed"
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
            altered=deepcopy(row);next(x for x in altered["Mounts"] if x["Destination"]=="/run/wokker-employee-sales-receipt")["RW"]=True
            with self.assertRaises(ValueError):c.profile(altered,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
    def test_exact_ui_overlay_profile_has_19_binds(self):
        row=deepcopy(self.row);row["Name"]=c.EMPLOYEE_NAME;row["Config"]["User"]="19002:19002";row["State"]={"Running":True}
        row["Config"]["Entrypoint"]=["python"];row["Config"]["Cmd"]=["-I","-B","/run/public_employee_sales_ui_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json"]
        row["HostConfig"]["AutoRemove"]=True;row["HostConfig"]["Tmpfs"]={"/tmp":"rw,noexec,nosuid,nodev,size=16m"}
        src={"/run/wokker-employee-sales-receipt":str(c.SALES_RUN),"/run/wokker-sales-ui-receipt":str(c.UI_RUN),**{dst:str(c.DURABLE_STATE/name) for dst,(name,_) in c.SALES_BASE_FILES.items()},**{dst:str(c.SALES_STATE/name) for dst,name in c.SALES_NEW_FILES.items()},**{dst:str(c.UI_STATE/name) for dst,name in {**c.UI_REPLACE,**c.UI_ADD}.items()}}
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in c.UI_MOUNTS.items()]
        with patch.object(c,"ui_employee_socket_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(len(row["Mounts"]),19);self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.EMPLOYEE_NAME)["name"],c.EMPLOYEE_NAME)
            bad=deepcopy(row);next(x for x in bad["Mounts"] if x["Destination"]=="/run/wokker-sales-ui-receipt")["Source"]="/run/unreviewed"
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
            bad=deepcopy(row);bad["Config"]["Cmd"].append("--shadow-http")
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
    def test_exact_android_overlay_profile_has_24_binds(self):
        row=deepcopy(self.row);row["Name"]=c.EMPLOYEE_NAME;row["Config"]["User"]="19002:19002";row["State"]={"Running":True}
        row["Config"]["Entrypoint"]=["python"];row["Config"]["Cmd"]=["-I","-B","/run/public_employee_android_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json","--android-receipt","/run/wokker-android-receipt/android.json"]
        row["HostConfig"]["AutoRemove"]=True;row["HostConfig"]["Tmpfs"]={"/tmp":"rw,noexec,nosuid,nodev,size=16m"}
        src={"/run/wokker-employee-sales-receipt":str(c.SALES_RUN),"/run/wokker-sales-ui-receipt":str(c.UI_RUN),"/run/wokker-android-receipt":str(c.ANDROID_RUN),**{dst:str(c.DURABLE_STATE/name) for dst,(name,_) in c.SALES_BASE_FILES.items()},**{dst:str(c.SALES_STATE/name) for dst,name in c.SALES_NEW_FILES.items()},**{dst:str(c.UI_STATE/name) for dst,name in {**c.UI_REPLACE,**c.UI_ADD}.items()},**{dst:str(c.ANDROID_STATE/name) for dst,name in c.ANDROID_ADD.items()}}
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in c.ANDROID_MOUNTS.items()]
        with patch.object(c,"android_employee_socket_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(len(row["Mounts"]),24);self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.EMPLOYEE_NAME)["name"],c.EMPLOYEE_NAME)
            bad=deepcopy(row);next(x for x in bad["Mounts"] if x["Destination"]=="/run/wokker-android-receipt")["Source"]="/run/unreviewed"
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
            bad=deepcopy(row);bad["Config"]["Cmd"].append("--shadow-http")
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
    def test_exact_guest_overlay_profile_has_26_binds(self):
        row=deepcopy(self.row);row["Name"]=c.EMPLOYEE_NAME;row["Config"]["User"]="19002:19002";row["State"]={"Running":True}
        row["Config"]["Entrypoint"]=["python"];row["Config"]["Cmd"]=["-I","-B","/run/public_employee_guest_held_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json","--android-receipt","/run/wokker-android-receipt/android.json","--guest-assets-receipt","/run/wokker-guest-assets-receipt/guest.json"]
        row["HostConfig"]["AutoRemove"]=True;row["HostConfig"]["Tmpfs"]={"/tmp":"rw,noexec,nosuid,nodev,size=16m"}
        src={"/run/wokker-employee-sales-receipt":str(c.SALES_RUN),"/run/wokker-sales-ui-receipt":str(c.UI_RUN),"/run/wokker-android-receipt":str(c.ANDROID_RUN),**{dst:str(c.DURABLE_STATE/name) for dst,(name,_) in c.SALES_BASE_FILES.items()},**{dst:str(c.SALES_STATE/name) for dst,name in c.SALES_NEW_FILES.items()},**{dst:str(c.UI_STATE/name) for dst,name in {**c.UI_REPLACE,**c.UI_ADD}.items()},**{dst:str(c.ANDROID_STATE/name) for dst,name in c.ANDROID_ADD.items()}}
        src.update({"/run/wokker-guest-assets-receipt":str(c.GUEST_RUN),"/run/public_employee_guest_held_runtime.py":str(c.GUEST_STATE/"public_employee_guest_held_runtime.py"),**{dst:str(c.GUEST_STATE/name) for dst,(name,_) in c.GUEST_REPLACE.items()}})
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in c.GUEST_MOUNTS.items()]
        with patch.object(c,"guest_employee_socket_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(len(row["Mounts"]),26);self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.EMPLOYEE_NAME)["name"],c.EMPLOYEE_NAME)
            bad=deepcopy(row);next(x for x in bad["Mounts"] if x["Destination"]=="/run/wokker-guest-assets-receipt")["Source"]="/run/unreviewed"
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
            bad=deepcopy(row);bad["Config"]["Cmd"].append("--shadow-http")
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
    def test_sales_proof_never_reads_auth_secret_or_financial_preview(self):
        base=Path(self.tmp.name);bs=base/"base";ss=base/"sales";run=base/"run";pd=base/"preview";sd=base/"socket"
        for p in (bs,ss,run,pd,sd):p.mkdir()
        auth=run/"auth.json";preview=pd/"preview.json";historical=bs/"pilot-public.json";salesfile=run/"sales.json"
        for p in (auth,preview,historical,salesfile):p.write_text("DO_NOT_READ")
        sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.addCleanup(sock.close);sock.bind(str(sd/"portal.sock"))
        sm=(sd/"portal.sock").lstat();t=datetime.now(timezone.utc);proxy=29002
        public=b"fixture-source";sp=hashlib.sha256(public).hexdigest();basefiles={dst:(name,sp) for dst,(name,_) in c.SALES_BASE_FILES.items()}
        sources={name:sp for name in c.SALES_SOURCES};drop=base/"drop.conf";unit=base/"unit.service"
        bdoc=dict(format="WOKKER_EMPLOYEE_DURABLE_ENTRY_STATE_V1",plan_pin="a"*64,
           plan=dict(scope="DURABLE_EXISTING_EMPLOYEE_ENTRY_ONLY_NO_SALES_NO_MODULE_WRITES",image_id=self.image,sales_public=False,module_writes=False))
        braw=json.dumps(bdoc).encode()
        plan=dict(format="WOKKER_EMPLOYEE_SALES_DURABLE_REVIEW_V1",shadow_only=False,scope="DURABLE_NATIVE_EMPLOYEE_SCOPED_STALE_REVENUE_ONLY_DIRECTORY_PEER_NO_BUSINESS_WRITES",
           base_image_id=self.image,operator_sha256=sp,source_sha256=sources,dropin_sha256=sp,source_transfer_sha256=c.SALES_TRANSFER_SHA,
           public_ingress=True,sales_public=True,session_continuity=True,metrics_qualified=False,historical_peer_enabled=False,business_writes=False,
           directory_role="wokker_native_employee_sales_directory",directory_columns="key,name,force_status,territory_manager_id",
           base_state_sha256=hashlib.sha256(braw).hexdigest(),base_plan_pin=bdoc["plan_pin"],hba_after="b"*64,ident_after="c"*64,
           directory_roster_sha256="d"*64,preview_sha256="e"*64,new_caddy_sha256="f"*64)
        pp=c.sha(plan);state=dict(format="WOKKER_EMPLOYEE_SALES_DURABLE_STATE_V1",plan=plan,plan_pin=pp,approval_pin="1"*64)
        applied=dict(format="EMPLOYEE_SALES_DURABLE_PREVIEW_APPLIED_V1",plan_pin=pp,session_continuity_preserved=True,
            publication_allowed=False,metrics_qualified=False,historical_peer_enabled=False,business_writes=False,checked_at=t.isoformat())
        peer=dict(format="EMPLOYEE_SALES_DIRECTORY_PEER_APPLIED_V1",plan_pin=pp,role=plan["directory_role"],hba_after=plan["hba_after"],ident_after=plan["ident_after"],roster_sha256=plan["directory_roster_sha256"],no_business_writes=True)
        peerraw=json.dumps(peer).encode()
        ready=dict(plan_pin=pp,container_id=self.id,socket_device=sm.st_dev,socket_inode=sm.st_ino)
        sales=dict(format="WOKKER_EMPLOYEE_SALES_DURABLE_PREVIEW_V1",mode="EXISTING_NATIVE_EMPLOYEE_SCOPED_REVENUE_DURABLE",runtime_uid=19002,runtime_gid=19002,
            auth_entry_receipt_sha256="2"*64,directory_peer_receipt_sha256=hashlib.sha256(peerraw).hexdigest(),preview_path=str(preview),preview_sha256=plan["preview_sha256"],
            transfer_receipt_sha256=c.SALES_TRANSFER_SHA,public_approval_pin=state["approval_pin"],release_plan_pin=pp,caddy_config_sha256=plan["new_caddy_sha256"],
            runtime_source_sha256=sp,created_at=t.isoformat(),public_ingress=True,sales_public=True,metrics_qualified=False,business_writes=False,historical_peer_enabled=False)
        read=[]
        def root_public(path,mode,*_):
            path=Path(path);read.append(path)
            known={bs/"state.json":braw,ss/"state.json":json.dumps(state).encode(),ss/"applied.json":json.dumps(applied).encode(),
                   ss/"directory-peer-applied.json":peerraw,run/"ready.json":json.dumps(ready).encode(),salesfile:json.dumps(sales).encode()}
            if path in known:return known[path]
            if path in {bs/"employee_durable_operator.py",ss/"employee_sales_durable_operator.py",drop,unit} or path in {bs/name for name,_ in basefiles.values()} or path in {ss/name for name in sources}:return public
            self.fail("unexpected read including secret or preview")
        mount_map=dict(c.SALES_MOUNTS);del mount_map[str(c.EMPLOYEE_SOCKET_DIR)];del mount_map[str(c.SALES_PREVIEW)];mount_map[str(sd)]=True;mount_map[str(pd)]=False
        src={"/run/wokker-employee-sales-receipt":str(run),**{dst:str(bs/name) for dst,(name,_) in basefiles.items()},**{dst:str(ss/name) for dst,name in c.SALES_NEW_FILES.items()}}
        mounts=[dict(type="bind",source=src.get(dst,dst),destination=dst,rw=rw) for dst,rw in mount_map.items()]
        real_lstat=Path.lstat
        def meta(path):
            st=real_lstat(path)
            if path in (bs,ss):return SimpleNamespace(st_mode=stat.S_IFDIR|0o700,st_uid=0)
            if path in (run,pd):return SimpleNamespace(st_mode=stat.S_IFDIR|0o750,st_uid=0,st_gid=19002)
            if path in (auth,preview,salesfile):return SimpleNamespace(st_mode=stat.S_IFREG|0o440,st_uid=0,st_gid=19002,st_nlink=1,st_size=st.st_size,st_dev=st.st_dev,st_ino=st.st_ino,st_mtime_ns=st.st_mtime_ns)
            if path==sd:return SimpleNamespace(st_mode=stat.S_IFDIR|0o710,st_uid=19002,st_gid=19002,st_dev=st.st_dev,st_ino=st.st_ino)
            if path==sd/"portal.sock":return SimpleNamespace(st_mode=stat.S_IFSOCK|0o660,st_uid=19002,st_gid=19002,st_dev=st.st_dev,st_ino=st.st_ino)
            return st
        with patch.object(c,"DURABLE_STATE",bs),patch.object(c,"SALES_STATE",ss),patch.object(c,"SALES_RUN",run),patch.object(c,"SALES_PREVIEW",pd),patch.object(c,"SALES_DROP",drop),patch.object(c,"DURABLE_UNIT",unit),patch.object(c,"EMPLOYEE_SOCKET_DIR",sd),patch.object(c,"SALES_MOUNTS",mount_map),patch.object(c,"SALES_BASE_FILES",basefiles),patch.object(c,"SALES_SOURCES",sources),\
             patch.object(c,"SALES_OPERATOR_SHA",sp),patch.object(c,"SALES_DROP_SHA",sp),patch.object(c,"DURABLE_OPERATOR_SHA",sp),patch.object(c,"DURABLE_UNIT_SHA",sp),patch.object(Path,"lstat",meta),patch.object(c,"read_root_public",side_effect=root_public),\
             patch.object(c.os,"getxattr",side_effect=lambda path,*_:c.acl(proxy,7,1) if path==sd else c.acl(proxy,6,6)):
            proof=c.sales_employee_socket_proof(mounts,self.image,self.id);self.assertEqual(len(proof["ready_sha256"]),64)
            self.assertNotIn(auth,read);self.assertNotIn(preview,read);self.assertNotIn(historical,read)
            sales["metrics_qualified"]=True
            with self.assertRaises(ValueError):c.sales_employee_socket_proof(mounts,self.image,self.id)
    def test_exact_full_reader_profile_and_opaque_current_directory(self):
        row=deepcopy(self.row);row["Name"]=c.FULL_READER_NAME;row["State"]={"Running":True};row["Config"].update(User="10008:11008",Entrypoint=["python"],Cmd=["-I","-B","/worker-code/private_reader_runtime.py"])
        row["HostConfig"].update(AutoRemove=True,Memory=384*2**20,NanoCpus=1000000000,PidsLimit=32,Tmpfs={"/tmp":"rw,noexec,nosuid,nodev,size=16m"})
        src={"/worker-code":str(c.FULL_WORKER_STATE/"code"),"/sales-legacy-source":str(c.FULL_WORKER_STATE/"legacy"),"/run/sales-full-reader-proof":str(c.FULL_WORKER_STATE/"reader-proof"),"/sales-core-normalized-reader":str(c.FULL_CURRENT)}
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in c.FULL_READER_MOUNTS.items()]
        with patch.object(c,"full_reader_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.FULL_READER_NAME)["name"],c.FULL_READER_NAME)
            bad=deepcopy(row);next(x for x in bad["Mounts"] if x["Destination"]=="/sales-core-normalized-reader")["RW"]=True
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.FULL_READER_NAME)
            bad=deepcopy(row);bad["Config"]["Env"].append("IIKO_API_KEY=fixture")
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.FULL_READER_NAME)
    def test_exact_full_side_profile_and_no_provider_mount(self):
        row=deepcopy(self.row);row["Name"]=c.FULL_SIDE_NAME;row["State"]={"Running":True};row["Config"].update(User="19002:19002",Entrypoint=["python"],Cmd=["-I","-B","/run/public_employee_full_sales_runtime.py","--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json","--android-receipt","/run/wokker-android-receipt/android.json","--guest-assets-receipt","/run/wokker-guest-assets-receipt/guest.json","--full-peer-receipt","/run/sales-full-portal-proof/peer.json","--sidecar-http"])
        row["HostConfig"].update(AutoRemove=True,Memory=512*2**20,NanoCpus=1000000000,PidsLimit=64,Tmpfs={"/tmp":"rw,noexec,nosuid,nodev,size=16m"})
        src={"/run/wokker-employee-sales-receipt":str(c.SALES_RUN),"/run/wokker-sales-ui-receipt":str(c.UI_RUN),"/run/wokker-android-receipt":str(c.ANDROID_RUN),"/run/wokker-guest-assets-receipt":str(c.GUEST_RUN),"/run/sales-full-portal-code":str(c.FULL_WORKER_STATE/"portal-code"),"/run/sales-full-portal-proof":str(c.FULL_WORKER_STATE/"portal-proof"),
             **{dst:str(c.DURABLE_STATE/name) for dst,(name,_) in c.SALES_BASE_FILES.items()},**{dst:str(c.SALES_STATE/name) for dst,name in c.SALES_NEW_FILES.items()},**{dst:str(c.UI_STATE/name) for dst,name in {**c.UI_REPLACE,**c.UI_ADD}.items()},**{dst:str(c.ANDROID_STATE/name) for dst,name in c.ANDROID_ADD.items()},**{dst:str(c.GUEST_STATE/name) for dst,(name,_) in c.GUEST_REPLACE.items()},**{dst:str(c.FULL_STATE/name) for dst,name in c.FULL_SIDE_SOURCE.items()},"/run/public_employee_guest_held_runtime.py":str(c.GUEST_STATE/"public_employee_guest_held_runtime.py")}
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in c.FULL_SIDE_MOUNTS.items()]
        with patch.object(c,"full_side_proof",return_value={"fixture":"pinned"}):
            self.assertEqual(len(row["Mounts"]),35);self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.FULL_SIDE_NAME)["name"],c.FULL_SIDE_NAME)
            bad=deepcopy(row);next(x for x in bad["Mounts"] if x["Destination"]==str(c.FULL_READER_SOCKET))["RW"]=True
            with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.FULL_SIDE_NAME)
    def test_full_cohort_requires_three_and_no_retirement(self):
        t=datetime.now(timezone.utc);exp=t+timedelta(hours=1);scope="c"*64;owner="d"*64
        a=dict(self.rec,name=c.EMPLOYEE_NAME);b=dict(self.rec,name=c.FULL_SIDE_NAME,id="e"*64);q=dict(self.rec,name=c.FULL_READER_NAME,id="f"*64)
        d=dict(version=1,action="CORE_COEXIST_NATIVE_PORTAL_ONLY",checked_at=t.isoformat(),expires_at=exp.isoformat(),scope_sha256=scope,owner_sha256=owner,containers=[a,b,q])
        with self.assertRaises(ValueError):c.validate_proof(dict(d,containers=[a,q]),scope,owner,exp,t)
        with self.assertRaises(ValueError):c.validate_proof(dict(d,containers=[a,b]),scope,owner,exp,t)
        allowed=c.validate_proof(d,scope,owner,exp,t);g=c.Guard(self.vault,allowed);g.allow_public_retirement();self.assertFalse(g.retirement)
        self.assertEqual(c.gitblob(b"abc"),"f2ba8f84ab5c1bce84a7b441cb1959cfc7093b7f")
    def test_full_exact_primary_wrapper_only(self):
        state=Path(self.tmp.name)/"emergency";state.mkdir();(state/"applied.json").touch()
        row=deepcopy(self.row);row["Name"]=c.EMPLOYEE_NAME;row["Config"]["User"]="19002:19002";row["State"]={"Running":True}
        row["Config"]["Entrypoint"]=["python"];row["Config"]["Cmd"]=["-I","-B",c.EMERGENCY_RUNTIME,"--receipt","/run/wokker-employee-sales-receipt/auth.json","--sales-receipt","/run/wokker-employee-sales-receipt/sales.json","--ui-receipt","/run/wokker-sales-ui-receipt/ui.json","--android-receipt","/run/wokker-android-receipt/android.json","--guest-assets-receipt","/run/wokker-guest-assets-receipt/guest.json"]
        row["HostConfig"].update(AutoRemove=True,Memory=512*2**20,NanoCpus=1000000000,PidsLimit=64,Tmpfs={"/tmp":"rw,noexec,nosuid,nodev,size=16m"})
        src={"/run/wokker-guest-assets-receipt":str(c.GUEST_RUN),"/run/wokker-employee-sales-receipt":str(c.SALES_RUN),"/run/wokker-sales-ui-receipt":str(c.UI_RUN),"/run/wokker-android-receipt":str(c.ANDROID_RUN),c.EMERGENCY_RUNTIME:str(state/"public_employee_guest_composed_runtime.py"),
             **{dst:str(c.DURABLE_STATE/name) for dst,(name,_) in c.SALES_BASE_FILES.items()},**{dst:str(c.SALES_STATE/name) for dst,name in c.SALES_NEW_FILES.items()},**{dst:str(c.UI_STATE/name) for dst,name in {**c.UI_REPLACE,**c.UI_ADD}.items()},**{dst:str(c.ANDROID_STATE/name) for dst,name in c.ANDROID_ADD.items()},**{dst:str(c.GUEST_STATE/name) for dst,(name,_) in c.GUEST_REPLACE.items()},"/run/public_employee_guest_held_runtime.py":str(c.GUEST_STATE/"public_employee_guest_held_runtime.py")}
        row["Mounts"]=[dict(Type="bind",Source=src.get(dst,dst),Destination=dst,RW=rw) for dst,rw in dict(c.GUEST_MOUNTS,**{c.EMERGENCY_RUNTIME:False}).items()]
        with patch.object(c,"FULL_STATE",state),patch.object(c,"full_state_proof",return_value={"base_id":self.id}),patch.object(c,"guest_employee_socket_proof",return_value={"fixture":"prior"}) as prior:
            self.assertEqual(len(row["Mounts"]),27);self.assertEqual(c.profile(row,self.vault,self.id,self.image,c.EMPLOYEE_NAME)["name"],c.EMPLOYEE_NAME)
            self.assertTrue(prior.call_args.kwargs["full"])
            for edit in ("rw","source","missing","cmd"):
                bad=deepcopy(row);m=next(x for x in bad["Mounts"] if x["Destination"]==c.EMERGENCY_RUNTIME)
                if edit=="rw":m["RW"]=True
                elif edit=="source":m["Source"]=str(state/"other.py")
                elif edit=="missing":bad["Mounts"].remove(m)
                else:bad["Config"]["Cmd"][2]="/run/public_employee_guest_held_runtime.py"
                with self.assertRaises(ValueError):c.profile(bad,self.vault,self.id,self.image,c.EMPLOYEE_NAME)
    def test_full_actual_three_ids_only(self):
        state=Path(self.tmp.name)/"emergency2";state.mkdir();(state/"applied.json").touch()
        other=Path(self.tmp.name)/"full";other.mkdir();(other/"applied.json").touch()
        a=self.id;q="f"*64;side="e"*64
        def actual(v,w,cid,img,name):return dict(self.rec,id=cid,name=name)
        with patch.object(c,"EMERGENCY_STATE",state),patch.object(c,"FULL_STATE",other),patch.object(c,"actual",side_effect=actual),patch.object(c,"dock",return_value=(a+"\n"+q+"\n"+side+"\n").encode()) as d:
            self.assertEqual(set(c.actual_full_cohort(self.vault,self.mount,a,side,q,self.image)),{a,q,side})
            with self.assertRaises(ValueError):c.actual_full_cohort(self.vault,self.mount,a,"ABSENT",q,self.image)
            d.return_value=(a+"\n"+q+"\n").encode()
            with self.assertRaises(ValueError):c.actual_full_cohort(self.vault,self.mount,a,side,q,self.image)
    def test_hotfix_sidecar_rejects_old_runtime_or_portal_source(self):
        bindings={dst:str(c.FULL_STATE/name) for dst,name in c.FULL_SIDE_SOURCE.items()}
        bindings.update({"/run/sales-full-portal-code":str(c.HOTFIX_STATE/"portal-code"),"/run/public_employee_full_sales_runtime.py":str(c.HOTFIX_STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py"),"/run/sales-full-portal-proof":str(c.FULL_WORKER_STATE/"portal-proof")})
        mounts=[dict(type="bind",source=bindings.get(dst,dst),destination=dst,rw=rw) for dst,rw in c.FULL_SIDE_MOUNTS.items()]
        with patch.object(c,"full_state_proof",return_value={"side_id":self.id,"base_id":"e"*64,"hotfix":{"fixture":"exact"}}),patch.object(c,"guest_employee_socket_proof",side_effect=RuntimeError("MOUNTS_PASSED")):
            with self.assertRaisesRegex(RuntimeError,"MOUNTS_PASSED"):c.full_side_proof(mounts,self.image,self.id)
            for dst,source in (("/run/public_employee_full_sales_runtime.py",str(c.FULL_STATE/"public_employee_full_sales_sidecar_runtime.py")),("/run/sales-full-portal-code",str(c.FULL_WORKER_STATE/"portal-code"))):
                bad=deepcopy(mounts);next(x for x in bad if x["destination"]==dst)["source"]=source
                with self.assertRaises(ValueError):c.full_side_proof(bad,self.image,self.id)
    def test_static_sidecar_only_new_two_ro_slots(self):
        bindings={dst:str(c.FULL_STATE/name) for dst,name in c.FULL_SIDE_SOURCE.items()}
        bindings.update({"/run/sales-full-portal-code":str(c.STATIC_STATE/"portal-code"),"/run/public_employee_full_sales_runtime.py":str(c.STATIC_STATE/"public_employee_full_sales_sidecar_static_assets_runtime.py"),"/run/sales-full-portal-proof":str(c.FULL_WORKER_STATE/"portal-proof")})
        mounts=[dict(type="bind",source=bindings.get(dst,dst),destination=dst,rw=rw) for dst,rw in c.FULL_SIDE_MOUNTS.items()]
        with patch.object(c,"full_state_proof",return_value={"side_id":self.id,"base_id":"e"*64,"hotfix":{"fixture":"prior"},"static":{"fixture":"exact"}}),patch.object(c,"guest_employee_socket_proof",side_effect=RuntimeError("MOUNTS_PASSED")):
            with self.assertRaisesRegex(RuntimeError,"MOUNTS_PASSED"):c.full_side_proof(mounts,self.image,self.id)
            for dst,source in (("/run/public_employee_full_sales_runtime.py",str(c.HOTFIX_STATE/"public_employee_full_sales_sidecar_realdictrow_runtime.py")),("/run/sales-full-portal-code",str(c.HOTFIX_STATE/"portal-code"))):
                bad=deepcopy(mounts);next(x for x in bad if x["destination"]==dst)["source"]=source
                with self.assertRaises(ValueError):c.full_side_proof(bad,self.image,self.id)
    def test_exact_repin_all_gitblobs_and_host_guard(self):
        for mapping in (c.FULL_PINS,c.FULL_SHADOW_PINS,c.FULL_HELPER_PINS,c.FULL_CODE_PINS):
            self.assertTrue(all(__import__("re").fullmatch("[a-f0-9]{40}",v) for v in mapping.values()))
        self.assertEqual(c.FULL_PINS["public_employee_full_sales_sidecar_runtime.py"],"8e4459ee7bbddc66c580ee04e889ddc8d020afc9")
        self.assertEqual(c.FULL_PINS["full_sales_web_shadow_off.py"],"78d1fdf2175789c807bc3afbb2d982c077ab39af")
        self.assertTrue(all(__import__("re").fullmatch("[a-f0-9]{40}",v) for v in (*c.EMERGENCY_PINS.values(),*c.HOTFIX_PINS.values())))
        host=Path(c.__file__).with_name("core_combined_sales_persistent_next_host_off.py").read_text()
        self.assertIn('"core_standing_coexist.py":"'+hashlib.sha256(Path(c.__file__).read_bytes()).hexdigest()+'"',host)
if __name__=="__main__":unittest.main()
