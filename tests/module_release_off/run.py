"""Synthetic release transaction on the exact #971 source-only fixture; no real delivery."""
from dataclasses import asdict
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import select
import subprocess as sp
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
sys.path.insert(0,str(HERE))
import plan as release_plan
spec=importlib.util.spec_from_file_location("orders_profile",REPO/"tests/module_orders_read_off/run.py")
orders=importlib.util.module_from_spec(spec);spec.loader.exec_module(orders)
tabell=orders.tabell;control=orders.control;base=orders.base;public=orders.public;need=orders.need

def git_plan(rev):
    raw=public.git("diff","--name-status","--no-renames","-z",release_plan.OLD,rev).decode().split("\x00")
    need(raw[-1]=="" and len(raw[:-1])%2==0,"git diff")
    changes=list(zip(raw[0:-1:2],raw[1:-1:2],strict=True))
    payload=public.read(rev,release_plan.PAYLOAD)
    old_source=public.read(release_plan.OLD,release_plan.SOURCE)
    release_plan.negative_checks(rev,payload,old_source)
    plan,candidate=release_plan.classify(release_plan.OLD,rev,changes,payload,old_source)
    # This synthetic plan only admits the exact reviewed delta, not arbitrary future
    # paths or version ranges. No release authorization is invented here.
    need(public.git("merge-base","--is-ancestor",release_plan.OLD,rev)==b"","candidate ancestry")
    need(public.read(rev,release_plan.SOURCE)==old_source,"baseline source unchanged")
    return plan,old_source,candidate

class ReleaseLab(orders.OrdersLab):
    def __init__(self,*args,plan,old_source,candidate,**kw):
        super().__init__(*args,**kw)
        self.plan=plan;self.old_source=old_source;self.candidate=candidate
        self.statefile=self.root/"active.json"
        self.stage_ok=None

    def build_release_images(self):
        image=self.images["orders"]  # existing verified source-only synthetic runtime
        _,shared=control.source_material()
        for role,revision,source in (("orders-release-base",self.plan.base,self.old_source),
                                     ("orders-release-candidate",self.plan.revision,self.candidate)):
            digest=release_plan.sha(source)
            dockerfile=(f'LABEL wokker.release.role=orders wokker.release.sha={revision} wokker.release.source={digest}\n'
                       "COPY orders_peer.py release-version probe.py contract.py /lab/\n")
            base.Lab.build(self,role,image,dockerfile,
                {"orders_peer.py":source,"release-version":(revision+" "+digest+"\n").encode(),
                 "probe.py":(HERE/"probe.py").read_bytes(),"contract.py":shared["contract.py"]})
        old=self.release_image("orders-release-base",self.plan.base,self.plan.old_source)
        candidate=self.release_image("orders-release-candidate",self.plan.revision,self.plan.new_source)
        need(old["id"]!=candidate["id"],"release image configs not distinct")
        return old,candidate

    def release_image(self,role,revision,digest):
        row=self.images[role];info=public.check_label(self.cfg,row["tag"],row["id"])
        c=info["Config"];labels=c["Labels"]
        need(labels.get("wokker.release.role")=="orders" and labels.get("wokker.release.sha")==revision
             and labels.get("wokker.release.source")==digest and c["User"]=="10007:11007"
             and c["Entrypoint"]==["python","orders_peer.py"] and c["Cmd"]==["--synthetic"],"release image contract")
        return {**row,"revision":revision,"source":digest}

    def version(self,cid,image):
        actual=self.engine("exec",cid,"cat","/lab/release-version").decode().strip()
        need(actual==image["revision"]+" "+image["source"],"running release version")

    def snapshot(self):
        return {r:self.inspect(r) for r in ("db","portal","control","tabell")}

    def replace_created(self,image):
        public.check_label(self.cfg,image["tag"],image["id"])
        path=self.root/"compose.json";data=json.loads(path.read_text())
        previous=data["services"]["orders"]["image"]
        need(previous==self.images["orders"]["tag"],"profile/active identity drift")
        data["services"]["orders"]["image"]=image["tag"]
        tmp=path.with_suffix(".next");tmp.write_text(json.dumps(data));os.replace(tmp,path)
        self.images["orders"]={"tag":image["tag"],"id":image["id"]}
        cfg=json.loads(self.compose("config","--format","json"))["services"]["orders"]
        need(cfg["image"].removeprefix("docker.io/")==image["tag"] and cfg["pull_policy"]=="never"
             and cfg["network_mode"]=="none" and not cfg.get("ports") and not cfg.get("build"),"effective release profile")
        # No up for DB, portal or any neighbor; pre-start inspect exact container.
        self.compose("up","--pull","never","--no-build","--no-deps","--no-start","--force-recreate","orders")
        cid=self.compose("ps","-a","-q","orders").decode().strip()
        need(re.fullmatch("[a-f0-9]{64}",cid),"candidate container")
        self.cids["orders"]=cid;self.inspect("orders",created=True)

    def private_create(self,image,role,volume):
        is_probe=role=="probe"
        uid="10003:11007" if is_probe else "10007:11007"
        mounts=[f"type=volume,source={volume},target=/orders"+(",readonly" if is_probe else ""),
                f"type=bind,source={self.keys/'orders-peer'},target=/keys/orders-peer,readonly",
                f"type=bind,source={self.keys/'empty'},target=/etc/resolv.conf,readonly"]
        if not is_probe:mounts += [f"type=volume,source={self.project}_pg,target=/var/run/postgresql,readonly",
                                  f"type=bind,source={self.keys/'orders'},target=/keys/orders,readonly"]
        args=["create","--pull=never","--name",self.project+"-release-"+role,"--network=none",
              "--read-only","--cap-drop=ALL","--security-opt=no-new-privileges","--pids-limit=64",
              "--memory=256m","--memory-swap=256m","--cpus=.25","--user",uid,
              "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m","--log-driver=none",
              "--env","ENTRY_FIXTURE=1"]
        for m in mounts:args+=["--mount",m]
        if is_probe:args+=["--entrypoint","python"]
        args += [image["id"]] + (["probe.py"] if is_probe else [])
        cid=self.engine(*args).decode().strip()
        try:
            row,=json.loads(self.engine("inspect",cid));h,c=row["HostConfig"],row["Config"]
            need(row["Id"]==cid and row["Image"]==image["id"] and row["State"]["Status"]=="created"
                 and c["User"]==uid and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] and not h["Privileged"]
                 and not h["PortBindings"] and not h["PublishAllPorts"] and not h["CapAdd"] and not h["Devices"]
                 and {x.upper().removeprefix("CAP_") for x in h["CapDrop"]}=={"ALL"},"stage container confinement")
            actual={(m["Name"],m["Destination"],m["RW"]) for m in row["Mounts"] if m["Type"]=="volume"}
            expected={(volume,"/orders",not is_probe)}
            if not is_probe:expected.add((self.project+"_pg","/var/run/postgresql",False))
            need(actual==expected,"stage volume scope")
            binds={(Path(m["Source"]).name,m["Destination"],m["RW"]) for m in row["Mounts"] if m["Type"]=="bind"}
            want={("orders-peer","/keys/orders-peer",False),("empty","/etc/resolv.conf",False)}
            if not is_probe:want.add(("orders","/keys/orders",False))
            need(binds==want,"stage key scope")
        except BaseException:
            self.engine("rm","-f","-v",cid)
            raise
        return cid

    def canary(self,image):
        volume=self.project+"_release_stage_"+secrets.token_hex(4)
        need(self.engine("volume","create","--label","wokker.release.fixture="+self.project,volume).decode().strip()==volume,
             "stage volume")
        worker=probe=None
        try:
            worker=self.private_create(image,"reader",volume);self.engine("start",worker)
            for _ in range(60):
                try:
                    self.engine("exec",worker,"python","-c","import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect('/orders/read.sock'); assert s.makefile().readline().strip()=='[403,null]'",stderr=sp.DEVNULL)
                    break
                except sp.CalledProcessError:
                    time.sleep(.25)
            else:raise RuntimeError("HOLD candidate staging health")
            self.version(worker,image)
            probe=self.private_create(image,"probe",volume)
            out=self.engine("start","-a",probe,stderr=sp.DEVNULL).decode().strip()
            need(out=="CANDIDATE_ACTUAL_PRIVATE_READ_CHECK_OK","candidate profile check")
            print(out,flush=True)
            self.stage_ok={"plan":asdict(self.plan),"image":image["id"],"source":image["source"],
                           "profile":"ORDERS_5_READ_ACTIONS_SYNTHETIC"}
        finally:
            if probe:self.engine("rm","-f","-v",probe)
            if worker:self.engine("rm","-f","-v",worker)
            self.engine("volume","rm",volume)

    def state(self):
        return json.loads(self.statefile.read_text())

    def save_state(self,image):
        # Private fixture receipt, not a production authorization/signature.
        temp=self.statefile.with_suffix(".next")
        with temp.open("x") as f:
            json.dump(image,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        os.replace(temp,self.statefile)

    def switch(self,candidate,expect,*,fault=False):
        with (self.root/"release.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            active=self.state()
            need(self.stage_ok=={"plan":asdict(self.plan),"image":candidate["id"],"source":candidate["source"],
                                 "profile":"ORDERS_5_READ_ACTIONS_SYNTHETIC"},"missing exact staged evidence")
            if active==candidate:
                before=self.snapshot();cid=self.cids["orders"]
                self.inspect("orders");self.version(cid,candidate)
                expect("UP_OK",b"up\n")
                need(before==self.snapshot() and cid==self.cids["orders"],"duplicate mutated state")
                print("RELEASE_NOOP_ALREADY_ACTIVE",flush=True);return "NOOP"
            need(active["revision"]==self.plan.base and active["source"]==self.plan.old_source and
                 self.images["orders"]=={"tag":active["tag"],"id":active["id"]},"stale release base")
            before=self.snapshot();oldid=self.cids["orders"]
            try:
                self.engine("stop","-t","5",oldid)
                expect("DOWN_OK",b"down\n")
                self.replace_created(candidate)
                need(self.cids["orders"]!=oldid,"did not replace target")
                if fault:
                    # Real container failure AFTER successful staged profile test.
                    # CI-only fault injection, no flag exists for real runtime.
                    self.engine("start",self.cids["orders"])
                    self.engine("stop","-t","1",self.cids["orders"])
                    row,=json.loads(self.engine("inspect",self.cids["orders"]))
                    need(row["State"]["Status"]=="exited","fault did not stop candidate")
                    raise release_plan.Hold("synthetic post-start crash")
                self.start("orders");self.version(self.cids["orders"],candidate)
                expect("UP_OK",b"up\n")
                need(self.snapshot()==before,"neighbor changed")
                self.save_state(candidate)
            except BaseException as error:
                # Restore prior exact config, health, version AND real HTTP parity.
                self.replace_created(active);self.start("orders");self.version(self.cids["orders"],active)
                expect("UP_OK",b"up\n")
                need(self.snapshot()==before and self.state()==active,"rollback state/neighbors")
                print("RELEASE_AUTOMATIC_ROLLBACK_OK",flush=True)
                if fault and isinstance(error,release_plan.Hold) and str(error)=="synthetic post-start crash":
                    return "ROLLED_BACK"
                raise
            print("RELEASE_ONE_CONTAINER_OK",flush=True)
            return "COMMITTED"

    def exercise(self):
        # Inherited profile already created all IDs but started none.
        old,candidate=self.build_release_images()
        self.replace_created(old)
        for role in ("db","init","control","tabell","orders","portal"):self.start(role)
        self.version(self.cids["orders"],old);self.save_state(old)
        client=sp.Popen(["docker","--config",str(self.cfg),"--host=unix:///var/run/docker.sock",
              "exec","-i",self.cids["portal"],"python","check_orders.py","--synthetic"],
              stdin=sp.PIPE,stdout=sp.PIPE,env=public.ENV)
        try:
            def expect(value,send=None):
                if send is not None:client.stdin.write(send);client.stdin.flush()
                need(select.select([client.stdout],[],[],40)[0],"release test timeout")
                output=client.stdout.readline().decode().strip()
                need(output==value,"release test result");print(output,flush=True)
            expect("ORDERS_ACTUAL_LIST_DETAIL_ROLE_OK",(self.keys/"login").read_bytes())
            neighbors=self.snapshot();baseline_id=self.cids["orders"]
            # Staging uses a separate socket and read-only DB, no active routes.
            self.canary(candidate)
            need(self.snapshot()==neighbors and self.cids["orders"]==baseline_id,"staging touched active")
            need(self.switch(candidate,expect,fault=True)=="ROLLED_BACK","fault rollback")
            need(self.switch(candidate,expect)=="COMMITTED","successful release")
            need(self.switch(candidate,expect)=="NOOP","repeat delivery")
            need(self.state()==candidate and self.snapshot()==neighbors,"final identity")
            client.stdin.close();need(client.wait(timeout=10)==0,"client exit")
        finally:
            if client.poll() is None:client.kill();client.wait(timeout=10)
        print("SOURCE_SHA_BUILD_PROFILE_RELEASE_ROLLBACK_SYNTHETIC_OK",flush=True)

    def cleanup(self):
        # Derived release layers reference the inherited Orders image. Remove
        # them first after exact Compose down handled by the parent cleanup.
        self.built=dict(reversed(list(self.built.items())))
        super().cleanup()

def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--synthetic":raise SystemExit("OFF")
    rev=sys.argv[-1];state=Path(os.path.abspath(sys.argv[2]))
    need(state==state.resolve(),"canonical prior state")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="module-release-cfg-") as cfg:
        cfg=Path(cfg);base.guard(cfg,rev);rows=base.prior(state,cfg)
        for pin in (control.CONTROL,control.ACL,control.PROOF,control.ENTRY,tabell.TABELL,tabell.CONTROL_STAGE,
                    orders.ORDERS,orders.TABELL_STAGE,release_plan.OLD):
            need(public.git("cat-file","-t",pin).strip()==b"commit","prior object")
        for path in (HERE/"run.py",HERE/"plan.py",HERE/"probe.py",HERE/"orders_change.json"):
            need(not path.is_symlink() and path.read_bytes()==public.read(rev,path.relative_to(REPO).as_posix()),"exact release fixture")
        for path in ("tests/module_orders_read_off/run.py","tests/module_orders_read_off/orders_peer.py",
                     "tests/module_orders_read_off/seed_orders.py","tests/module_orders_read_off/check_orders.py"):
            need((REPO/path).read_bytes()==public.read(release_plan.OLD,path),"exact prior runtime")
        plan,old,candidate=git_plan(rev)
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="module-release-",dir="/dev/shm") as root:
            lab=ReleaseLab(cfg,Path(root),rows,rev,plan=plan,old_source=old,candidate=candidate)
            try:lab.prepare();lab.exercise()
            finally:lab.cleanup()
        need(base.prior(state,cfg)==rows,"prior changed")
    print("RELEASE_SYNTHETIC_CLEAN_EXIT",flush=True)

if __name__=="__main__":main()
