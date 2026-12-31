"""Synthetic only: shared login and independent private module entry probes on Debian26."""
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BASE = "f4696942071ce9f24d0c84f086fe066fb341f8c9"
PINS = {"routes/portal_control.py":"c4d80bca1690e29657670a2f954180fd35e58341",
        "routes/portal_timesheet.py":"15bbc76839a5a1047c23ef609e2f906a7aa0cf19",
        "routes/portal_orders.py":"293ab8e4b8f0b72c0301dd1227215c3a635e4c8d",
        "routes/portal_pilot.py":"d10419bb2825321928ebc02939ec66891708b44c"}
UIDS = {"control": 10005, "tabell": 10006, "orders": 10007}
spec = importlib.util.spec_from_file_location("public_inputs",REPO/"tests/central_entry_source26/entry.py")
public = importlib.util.module_from_spec(spec); spec.loader.exec_module(public)
need = public.need

def prior(state,cfg):
    public.private(state)
    receipt = state/"receipt.json"
    need(not receipt.is_symlink() and receipt.is_file() and receipt.stat().st_uid==0
         and receipt.stat().st_mode&0o077==0 and receipt.stat().st_size<8192,"private receipt")
    data=json.loads(receipt.read_text()); rows=data.pop("images")
    need(set(rows)==set(public.ROLES) and data=={"kind":"SOURCE_BUILD_ONLY","build":BASE,"auth":public.AUTH,
        "transport":public.PORTABLE,"wheel_lock":public.sha(public.HERE/"wheels.json"),
        "compose":public.sha(public.HERE/"compose.json")},"exact #963 receipt")
    for role,row in rows.items(): public.receipt_image(cfg,role,row,BASE)
    return rows

def guard(cfg,rev):
    public.verify_source(rev);public.exact_engine(cfg)
    need({n for _,n in socket.if_nameindex()}=={"lo"}
         and os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"),"private net namespace")
    need(public.docker(cfg,"info","--format","{{.CgroupVersion}}").strip()==b"2","cgroup v2")
    for file in ("run.py","gateway.py","peer.py","check_modules.py"):
        p=HERE/file
        need(not p.is_symlink() and p.read_bytes()==public.read(rev,p.relative_to(REPO).as_posix()),"exact source")
    for p,sha in PINS.items():
        need(public.git("rev-parse",public.AUTH+":"+p).decode().strip()==sha,"prior module route blob")
    public.check_bases(cfg)

class Lab:
    def __init__(self,cfg,root,rows,revision):
        self.cfg,self.root,self.rows,self.revision=cfg,root,rows,revision
        self.project="wokmodules"+secrets.token_hex(8)
        self.images={"db":rows["db"]}
        self.built={}
        self.cids={}
        self.keys=root/"keys"; self.keys.mkdir()
        (self.keys/"empty").touch()
        for name in ("admin","session","auth","login"):
            (self.keys/name).write_text(secrets.token_hex(32)+"\n")
        sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
            "-subj","/CN=wokkeruser.ru","-addext","subjectAltName=DNS:wokkeruser.ru",
            "-keyout",self.keys/"tls.key","-out",self.keys/"tls.crt"],env=public.ENV,check=True,
            stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        for f in self.keys.iterdir(): f.chmod(0o444)

    def engine(self,*args,**kw):
        return public.docker(self.cfg,*args,**kw)

    def compose(self,*args,**kw):
        return self.engine("compose","--project-name",self.project,"--profile","synthetic",
                           "-f",self.root/"compose.json",*args,**kw)

    def build(self,role,base,dockerfile,source):
        public.check_label(self.cfg,base["tag"],base["id"])
        ctx=self.root/("ctx-"+role);ctx.mkdir()
        (ctx/"Dockerfile").write_text("FROM "+base["tag"]+"\n"+dockerfile)
        for key,value in source.items():
            target=ctx/key;target.write_bytes(value);target.chmod(0o644)  # public source in non-root image
        tag="wokker-module-entry:"+self.project+"-"+role
        self.engine("build","--pull=false","--network=none","--platform=linux/amd64",
                    "--memory=1g","--cpu-period=100000","--cpu-quota=100000",
                    "--label","wokker.module.entry="+self.revision,"-q","-t",tag,ctx)
        ident=self.engine("image","inspect","--format","{{.Id}}",tag).decode().strip()
        need(re.fullmatch("sha256:[a-f0-9]{64}",ident),"local config identity")
        self.built[role]={"tag":tag,"id":ident}
        self.images[role]=self.built[role]
        public.check_label(self.cfg,tag,ident)

    def prepare(self):
        portal=public.read(public.AUTH,"tests/central_entry_off/portal.py").decode()
        old='gate.mount(app, gate.Approval(99, "own", date(2001, 1, 1)))'
        need(portal.count(old)==1,"central entry interface")
        portal=portal.replace(old,"from gateway import mount; mount(app)")
        self.build("portal",self.rows["portal"],
            "COPY portal.py gateway.py check_modules.py /lab/\n",
            {"portal.py":portal.encode(),"gateway.py":(HERE/"gateway.py").read_bytes(),
             "check_modules.py":(HERE/"check_modules.py").read_bytes()})
        self.images["init"]=self.images["portal"]
        for module,uid in UIDS.items():
            gid=uid+1000
            self.build(module,self.rows["probe"],
                f"USER root\nRUN chown {uid}:{gid} /reader && chmod 2750 /reader\nCOPY peer.py /lab/peer.py\n"
                f"USER {uid}:{gid}\nENTRYPOINT [\"python\",\"-I\",\"peer.py\"]\nCMD [\"{module}\"]\n",
                {"peer.py":(HERE/"peer.py").read_bytes()})
        original=json.loads((public.HERE/"compose.json").read_text())
        s=original["services"]
        profile={"services":{k:deepcopy(s[k]) for k in ("db","init","portal")},
                 "volumes":{"pg":{}}}
        p=profile["services"]
        p["portal"]["volumes"]=[m for m in p["portal"]["volumes"] if m!="ipc:/reader:ro"]
        p["portal"]["group_add"]=[str(uid+1000) for uid in UIDS.values()]
        for module,uid in UIDS.items():
            p[module]=deepcopy(s["probe"])
            p[module]["volumes"]=[module+":/reader",str(self.keys/"empty")+":/etc/resolv.conf:ro"]
            p[module]["user"]=f"{uid}:{uid+1000}"
            p[module]["mem_limit"]="128m";p[module]["cpus"]=0.25
            p["portal"]["volumes"].append(module+":/peers/"+module+":ro")
            profile["volumes"][module]={}
            # No auth/PG mount; probe image contains only the Python peer.
        for role,service in p.items():
            service["image"]=self.images[role]["tag"]
            service["volumes"]=[m.replace("${SECRETS}",str(self.keys)) for m in service.get("volumes",[])]
            need(service["network_mode"]=="none" and service["pull_policy"]=="never" and
                 not {"ports","build","networks","env_file","privileged"}&service.keys(),"private compose")
        (self.root/"compose.json").write_text(json.dumps(profile))
        effective=json.loads(self.compose("config","--format","json"))
        need(set(effective["services"])==set(p),"service set")
        for role,svc in effective["services"].items():
            need(svc["network_mode"]=="none" and svc["pull_policy"]=="never" and
                 not svc.get("ports") and not svc.get("build") and not svc.get("privileged"),
                 "effective profile")
        # No run --pull flag on Compose 2.26. Create everything without startup,
        # inspect actual immutable config IDs and confinement, THEN start IDs.
        self.compose("up","--pull","never","--no-build","--no-start")
        for role in p:
            cid=self.compose("ps","-a","-q",role).decode().strip()
            need(re.fullmatch("[a-f0-9]{64}",cid),"container ID")
            self.cids[role]=cid
            self.inspect(role,created=True)

    def inspect(self,role,created=False):
        cid=self.cids[role];row,=json.loads(self.engine("container","inspect",cid))
        h,c=row["HostConfig"],row["Config"]
        need(row["Id"]==cid and row["Image"]==self.images[role]["id"] and
             c["Labels"]["com.docker.compose.project"]==self.project and
             c["Labels"]["com.docker.compose.service"]==role and h["NetworkMode"]=="none"
             and not h["Privileged"] and not h["PortBindings"] and not h["PublishAllPorts"]
             and not h["CapAdd"] and not h["Devices"],"container identity/isolation")
        if created:need(row["State"]["Status"]=="created","not started")
        mounts=row["Mounts"]
        if role!="db":
            need(h["ReadonlyRootfs"] and {v.upper().removeprefix("CAP_") for v in h["CapDrop"]}=={"ALL"}
                 and "no-new-privileges:true" in h["SecurityOpt"],"nonroot confinement")
        for m in mounts:
            if m["Type"]=="bind":
                need(Path(m["Source"]).parent==self.keys and not m["RW"],"unexpected bind")
            elif m["Type"]=="volume":
                need(m["Name"].startswith(self.project+"_"),"foreign volume")
            else:need(m["Type"]=="tmpfs","unexpected mount")
        if role in UIDS:
            need(c["User"]==f"{UIDS[role]}:{UIDS[role]+1000}" and
                 [(m["Name"],m["Destination"],m["RW"]) for m in mounts if m["Type"]=="volume"]==
                 [(self.project+"_"+role,"/reader",True)] and
                 [(m["Source"],m["Destination"],m["RW"]) for m in mounts if m["Type"]=="bind"]==
                 [(str(self.keys/"empty"),"/etc/resolv.conf",False)],"peer volume/credential isolation")
        return (cid,row["State"]["StartedAt"])

    def start(self,role):
        self.engine("start",self.cids[role])
        for _ in range(80):
            row,=json.loads(self.engine("inspect",self.cids[role]))
            if role=="init":
                if row["State"]["Status"]=="exited":
                    need(row["State"]["ExitCode"]==0,"seed failed");return
            elif row["State"].get("Health",{}).get("Status")=="healthy":
                self.inspect(role)
                return
            time.sleep(.5)
        raise RuntimeError("HOLD health "+role)

    def sql(self,statement):
        return self.engine("exec","-i",self.cids["db"],"sh","-ec",
            'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d sales_history_auth_fixture',
            input=statement.encode())

    def exercise(self):
        for role in ("db","init",*UIDS,"portal"):self.start(role)
        def running():
            return {r:self.inspect(r) for r in ("db","portal",*UIDS)}
        before=running()
        for role in UIDS:
            self.engine("exec",self.cids[role],"sh","-ec",
                'test ! -e /keys && test ! -s /etc/resolv.conf && test ! -S /var/run/postgresql/.s.PGSQL.5432 && test "$(ls /sys/class/net)" = lo && test "$(stat -c %a /reader/entry.sock)" = 660')
        client=sp.Popen(["docker","--config",str(self.cfg),"--host=unix:///var/run/docker.sock",
              "exec","-i",self.cids["portal"],"python","check_modules.py","--synthetic"],
              stdin=sp.PIPE,stdout=sp.PIPE,env=public.ENV)
        try:
            def expect(value,send=None):
                if send is not None:client.stdin.write(send);client.stdin.flush()
                need(select.select([client.stdout],[],[],40)[0],"probe timeout")
                output=client.stdout.readline().decode().strip()
                need(output==value,"probe result");print(output,flush=True)
            expect("SHARED_LOGIN_ALLOWLIST_OK",(self.keys/"login").read_bytes())
            self.sql("UPDATE users SET is_super_admin=false WHERE user_id=99")
            expect("DENIED_OK",b"denied\n")
            self.sql("UPDATE users SET is_super_admin=true WHERE user_id=99")
            expect("UP_OK",b"up\n")
            for role in UIDS:
                self.engine("stop","-t","5",self.cids[role])
                expect(role.upper()+"_OK",(role+"\n").encode())
                self.start(role)
                expect("UP_OK",b"up\n")
                after=running()
                need(before.pop(role)!=after[role] and before=={k:v for k,v in after.items() if k!=role},
                     "neighbor restarted")
                before=after
            self.engine("exec",self.cids["orders"],"touch","/tmp/pause")
            expect("START_OK",b"start\n")
            self.engine("exec",self.cids["orders"],"sh","-ec",
                'for i in $(seq 1 80); do test ! -f /tmp/waiting || exit 0; sleep .05; done; exit 1')
            expect("LOGOUT_OK",b"logout\n")
            self.engine("exec",self.cids["orders"],"rm","/tmp/pause")
            expect("REVOKED_OK",b"revoked\n")
            client.stdin.close()
            need(client.wait(timeout=10)==0,"client exit")
        finally:
            if client.poll() is None:client.kill();client.wait(timeout=10)
        need(self.sql("SELECT count(*) FROM web_sessions WHERE user_id=99").strip()==b"0","owner sessions revoked")
        print("MODULE_ENTRY_SHARED_AUTH_RESTART_OK; data routes and invoices HOLD",flush=True)

    def cleanup(self):
        if (self.root/"compose.json").exists():
            self.compose("down","-v","--timeout","8")
            need(not self.engine("ps","-aq","--filter","label=com.docker.compose.project="+self.project).strip(),
                 "container cleanup")
            need(not self.engine("volume","ls","-q","--filter","label=com.docker.compose.project="+self.project).strip(),
                 "volume cleanup")
        for row in self.built.values():
            public.check_label(self.cfg,row["tag"],row["id"])
            self.engine("image","rm",row["tag"])

def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--synthetic":raise SystemExit("OFF")
    rev=sys.argv[3];state=Path(os.path.abspath(sys.argv[2]))
    need(state==state.resolve(),"canonical prior state")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="module-entry-cfg-") as cfg:
        cfg=Path(cfg);guard(cfg,rev);rows=prior(state,cfg)
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="module-entry-",dir="/dev/shm") as root:
            lab=Lab(cfg,Path(root),rows,rev)
            try:lab.prepare();lab.exercise()
            finally:lab.cleanup()
        need(prior(state,cfg)==rows,"prior changed")
    print("MODULE_ENTRY_CLEAN_EXIT",flush=True)

if __name__=="__main__":main()
