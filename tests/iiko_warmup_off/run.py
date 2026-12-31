"""Standalone synthetic historical replay operator. No portal/Sales/collector/provider container."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
spec=importlib.util.spec_from_file_location("public_inputs",REPO/"tests/central_entry_source26/entry.py")
public=importlib.util.module_from_spec(spec);spec.loader.exec_module(public)
need=public.need
BASE="f4696942071ce9f24d0c84f086fe066fb341f8c9"
KERNEL="d08cdd764af097badd9908e3006499d9527893ca"
PORTABLE="362a7bbef172778c4fbb62618fc9967838f45ade"
TARGET="wokker_iiko_replay_fixture"
ROLE_KEYS={"seed":("admin","source-writer","source-reader","replay-writer","replay-reader"),
           "source":("source-reader",),"writer":("replay-writer",),"reader":("replay-reader",)}
UIDS={"seed":10004,"source":10005,"writer":10006,"reader":10007}

def sha(raw):return hashlib.sha256(raw).hexdigest()
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def prior(state,cfg):
    public.private(state);path=state/"receipt.json"
    need(not path.is_symlink() and path.is_file() and path.stat().st_uid==0 and path.stat().st_mode&0o077==0
         and path.stat().st_size<8192,"private receipt")
    data=json.loads(path.read_text());rows=data.pop("images")
    need(set(rows)==set(public.ROLES) and data=={"kind":"SOURCE_BUILD_ONLY","build":BASE,"auth":public.AUTH,
         "transport":public.PORTABLE,"wheel_lock":public.sha(public.HERE/"wheels.json"),
         "compose":public.sha(public.HERE/"compose.json")},"prior source receipt")
    return public.receipt_image(cfg,"portal",rows["portal"],BASE)

class Lab:
    def __init__(self,cfg,root,portal,revision):
        self.cfg,self.root,self.portal,self.revision=cfg,root,portal,revision
        self.project="wokwarm"+secrets.token_hex(8)
        self.volume=self.project+"_pg"
        self.tags={}
        self.db=None
        self.keys=root/"keys";self.keys.mkdir()
        (self.keys/"empty").touch()
        for name in ROLE_KEYS["seed"]:(self.keys/name).write_text(secrets.token_hex(32)+"\n")
        for p in self.keys.iterdir():p.chmod(0o444)

    def engine(self,*args,**kw):return public.docker(self.cfg,*args,**kw)

    def build(self,role,dockerfile,files,executable=()):
        ctx=self.root/("ctx-"+role);ctx.mkdir()
        (ctx/"Dockerfile").write_text(dockerfile)
        for name,data in files.items():
            path=ctx/name;path.write_bytes(data);path.chmod(0o755 if name in executable else 0o644)
        tag="wokker-core-warmup:"+self.project+"-"+role
        self.engine("build","--pull=false","--network=none","--platform=linux/amd64","--memory=1g",
                    "--cpu-period=100000","--cpu-quota=100000","--label","wokker.warmup.synthetic="+self.revision,
                    "-q","-t",tag,ctx)
        ident=self.engine("image","inspect","--format","{{.Id}}",tag).decode().strip()
        need(re.fullmatch("sha256:[a-f0-9]{64}",ident),"image config")
        self.tags[role]=(tag,ident);public.check_label(self.cfg,tag,ident)

    def prepare(self):
        public.check_bases(self.cfg);public.check_label(self.cfg,self.portal["tag"],self.portal["id"])
        # Exact psycopg2 binary wheel already verified in #963 source receipt.
        # Only the dependency is copied, never app/portal/sales/collector code.
        self.build("worker",f"FROM {self.portal['tag']} AS deps\nFROM {public.base_tag('python')}\n"
            "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1\nWORKDIR /lab\n"
            "COPY --from=deps /usr/local/lib/python3.11/site-packages/psycopg2/ /usr/local/lib/python3.11/site-packages/psycopg2/\n"
            "COPY --from=deps /usr/local/lib/python3.11/site-packages/psycopg2_binary.libs/ /usr/local/lib/python3.11/site-packages/psycopg2_binary.libs/\n"
            "COPY fixture.py replay.py modular_iiko_kernel.py kernel.sql replay.sql /lab/\n"
            "USER 10006:10006\nENTRYPOINT [\"python\",\"fixture.py\"]\n",
            {"fixture.py":(HERE/"fixture.py").read_bytes(),"replay.py":(HERE/"replay.py").read_bytes(),
             "replay.sql":(HERE/"replay.sql").read_bytes(),
             "modular_iiko_kernel.py":public.read(KERNEL,"utils/modular_iiko_kernel.py"),
             "kernel.sql":public.read(KERNEL,"tests/fixtures/modular_iiko_kernel_pg17.sql")})
        pg=public.read(PORTABLE,"tests/portable_off/pg-off.sh").decode()
        need(pg.count("wokker_iiko_kernel_fixture")==1,"exact PG guard")
        self.build("db",f"FROM {public.base_tag('postgres')}\nCOPY pg-off /usr/local/bin/pg-off\nENTRYPOINT [\"/usr/local/bin/pg-off\"]\n",
                   {"pg-off":pg.replace("wokker_iiko_kernel_fixture",TARGET).encode()},("pg-off",))
        need(self.engine("volume","create","--label","wokker.warmup.project="+self.project,self.volume).decode().strip()==self.volume,"volume")
        image=self.tags["db"][1]
        cid=self.engine("create","--pull=never","--name",self.project+"-db","--label","wokker.warmup.project="+self.project,
            "--network=none","--memory=1536m","--memory-swap=1536m","--cpus=1.5","--pids-limit=96",
            "--security-opt=no-new-privileges","--log-driver=none",
            "--tmpfs=/var/lib/postgresql/data:rw,noexec,nosuid,nodev,size=512m",
            "--mount",f"type=volume,source={self.volume},target=/var/run/postgresql",
            "--mount",f"type=bind,source={self.keys/'admin'},target=/keys/admin,readonly",
            "--mount",f"type=bind,source={self.keys/'empty'},target=/etc/resolv.conf,readonly",
            "-e","POSTGRES_DB="+TARGET,"-e","POSTGRES_USER=fixture_admin","-e","POSTGRES_PASSWORD_FILE=/keys/admin",
            "-e","POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=reject --data-checksums",
            image,"postgres","-c","shared_buffers=64MB","-c","max_connections=24","-c","statement_timeout=5000",
            "-c","log_statement=none","-c","log_min_error_statement=panic").decode().strip()
        self.db=cid
        row,=json.loads(self.engine("inspect",cid));h=row["HostConfig"]
        need(row["Image"]==image and row["State"]["Status"]=="created" and h["NetworkMode"]=="none"
             and not h["Privileged"] and not h["PortBindings"] and not h["PublishAllPorts"],"DB isolation")
        need({(m["Name"],m["Destination"],m["RW"]) for m in row["Mounts"] if m["Type"]=="volume"}
             =={(self.volume,"/var/run/postgresql",True)},"DB volume")
        need({(Path(m["Source"]).name,m["Destination"],m["RW"]) for m in row["Mounts"] if m["Type"]=="bind"}
             =={("admin","/keys/admin",False),("empty","/etc/resolv.conf",False)},"DB key")
        need("/var/lib/postgresql/data" in h["Tmpfs"],"DB tmpfs")
        self.engine("start",cid)
        for _ in range(90):
            try:
                self.engine("exec",cid,"sh","-ec",
                    'test "$(head -1 /var/lib/postgresql/data/postmaster.pid)" = 1 && PGPASSWORD="$(cat /keys/admin)" psql -U fixture_admin -d '+TARGET+" -XAtqc 'SELECT 1' | grep -qx 1",
                    stderr=sp.DEVNULL)
                break
            except sp.CalledProcessError:time.sleep(.4)
        else:raise RuntimeError("HOLD PG17 fixture")
        self.engine("exec",cid,"sh","-ec",'test "$(ls /sys/class/net)" = lo; test ! -s /etc/resolv.conf; test "$(stat -f -c %T /var/lib/postgresql/data)" = tmpfs')
        need(self.worker("seed",["seed"]).strip()==b"SYNTHETIC_SOURCE_SEEDED_NO_COLLECTOR","fixture seed")
        for role in ("source","writer","reader"):
            need(self.worker(role,["acl",role]).strip()==b"ACL_OK","role ACL")
        print("SOURCE_TARGET_ACL_NO_PROVIDER_OK",flush=True)

    def worker(self,role,args,data=None):
        image=self.tags["worker"][1];uid=UIDS[role]
        command=["create","--pull=never","--name",self.project+"-"+role+"-"+secrets.token_hex(4),
                 "--label","wokker.warmup.project="+self.project,"--network=none","--read-only","--cap-drop=ALL",
                 "--security-opt=no-new-privileges","--pids-limit=64","--memory=512m","--memory-swap=512m",
                 "--cpus=1","--user",f"{uid}:{uid}","--log-driver=none","--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
                 "-e","WARMUP_FIXTURE=1","--mount",f"type=volume,source={self.volume},target=/var/run/postgresql,readonly"]
        keys=(*ROLE_KEYS[role],"empty")
        for name in keys:
            dst="/etc/resolv.conf" if name=="empty" else "/keys/"+name
            command+=["--mount",f"type=bind,source={self.keys/name},target={dst},readonly"]
        if data is not None:command+=["-i"]
        cid=self.engine(*command,image,*args).decode().strip()
        try:
            row,=json.loads(self.engine("inspect",cid));h=row["HostConfig"]
            need(row["Image"]==image and row["State"]["Status"]=="created" and row["Config"]["User"]==f"{uid}:{uid}"
                 and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] and not h["Privileged"] and
                 not h["PortBindings"] and not h["PublishAllPorts"] and not h["CapAdd"] and not h["Devices"]
                 and {x.upper().removeprefix("CAP_") for x in h["CapDrop"]}=={"ALL"},"worker isolation")
            need({(m["Name"],m["Destination"],m["RW"]) for m in row["Mounts"] if m["Type"]=="volume"}
                 =={(self.volume,"/var/run/postgresql",False)},"worker PG socket")
            need({(Path(m["Source"]).name,m["Destination"],m["RW"]) for m in row["Mounts"] if m["Type"]=="bind"}
                 =={(name,"/etc/resolv.conf" if name=="empty" else "/keys/"+name,False) for name in keys},"worker keys")
            command=["start","-a"]+(["-i"] if data is not None else [])+[cid]
            return self.engine(*command,input=data,stderr=sp.DEVNULL)
        finally:self.engine("rm","-f","-v",cid)

    def fixture(self):
        def read():return json.loads(self.worker("reader",["verify"]))
        def inventory():return json.loads(self.worker("seed",["inventory"]))
        def apply(raw,expected,result):
            # Synthetic root source witness supplies expected digest independently
            # to target process. Real authenticated manifest is a separate HOLD.
            out=json.loads(self.worker("writer",["import"],(expected+"\n").encode()+raw))
            need(out["result"]==result,"replay expected "+result)
            return out["ms"]
        raw=self.worker("source",["export","all"]);expected=sha(raw)
        cold=apply(raw,expected,"HISTORICAL_LAST_GOOD_ONLY")
        state=read();before=inventory()
        need(state["rows"]==252 and state["points"]==18 and state["stale"]==252 and state["unknown"]==252 and state["gen"]==252 and state["separate"]==0
             and before["snapshots"]==252 and before["counts"][0]==252 and before["counts"][2]==1,"cold evidence")
        warm=apply(raw,expected,"WARM_NOOP")
        need(read()==state and inventory()==before,"warm changed stored state")
        print("COLD_WARM_REPLAY_OK points=18 dates=14 groups=18144 cold_ms="+str(cold)+" warm_ms="+str(warm),flush=True)
        apply(raw,"0"*64,"HOLD_EXPORT_DIGEST")
        apply(raw,"","HOLD_EXPORT_DIGEST")
        # These are independently pinned *malformed synthetic* envelopes, not
        # claimed real source evidence; tests semantic rejection beyond SHA.
        def negative(mutator,result):
            obj=json.loads(raw);mutator(obj);bad=canonical(obj);apply(bad,sha(bad),result)
        negative(lambda e:e.update(kind="legacy-sales-file"),"HOLD_LEGACY_OR_UNCERTIFIED")
        negative(lambda e:e.update(account="00000000-0000-0000-0000-000000000001"),"HOLD_SOURCE_SCOPE")
        negative(lambda e:e.update(revision="00000000-0000-0000-0000-000000000002"),"HOLD_SOURCE_SCOPE")
        negative(lambda e:e.update(captured_at="2999-01-01T00:00:00+00:00"),"HOLD_SOURCE_FUTURE")
        negative(lambda e:e["snapshots"][0].update(mapping="0"*64),"HOLD_MAPPING")
        negative(lambda e:e["snapshots"][0].update(business_day="2000-01-01"),"HOLD_MOSCOW_PAIR_OR_TIME")
        negative(lambda e:e["snapshots"].pop(),"HOLD_INCOMPLETE_PAIR")
        negative(lambda e:e["snapshots"].append(e["snapshots"][0]),"HOLD_DUPLICATE_DAY")
        negative(lambda e:e["snapshots"][0].update(complete=False),"HOLD_SOURCE_VERSION")
        negative(lambda e:e["snapshots"][0]["rows"][0].update(amount="999.00"),"HOLD_SOURCE_DIGEST")
        def changed_same_generation(e):
            s=e["snapshots"][-1]
            s["rows"][0]["amount"]="999.00"
            s["digest"]=sha(canonical(sorted(s["rows"],key=lambda r:(r["hour"],r["payment"]))))
        negative(changed_same_generation,"HOLD_SOURCE_EQUIVOCATION")
        negative(lambda e:e["snapshots"][-1].update(generation=3),"HOLD_SOURCE_GAP_OR_EQUIVOCATION")
        need(read()==state and inventory()==before,"negative partially published")
        print("PROVENANCE_MAPPING_MOSCOW_ATOMIC_NEGATIVES_OK",flush=True)
        need(self.worker("seed",["mutate"]).strip()==b"SYNTHETIC_SOURCE_DELTA_OK","source fixture delta")
        delta=self.worker("source",["export","delta"]);delta_digest=sha(delta)
        need(self.worker("seed",["budget",str(64*1024*1024)]).strip()==b"FIXTURE_BUDGET_SET","fixture budget")
        apply(delta,delta_digest,"HOLD_REPLAY_BUDGET")
        limited=inventory()
        need(read()==state and limited["snapshots"]==before["snapshots"] and limited["counts"][2]==before["counts"][2]
             and limited["content_hash"]==before["content_hash"] and limited["publication_hash"]==before["publication_hash"],"budget partially published")
        need(self.worker("seed",["budget",str(before["counts"][1])]).strip()==b"FIXTURE_BUDGET_SET","fixture budget restore")
        need(inventory()==before,"fixture quota restore")
        apply(delta,delta_digest,"HISTORICAL_LAST_GOOD_ONLY")
        after=inventory();new=read()
        need(new["rows"]==252 and new["stale"]==252 and new["gen"]==253 and new["unknown"]==252 and new["separate"]==1
             and after["snapshots"]==253 and after["counts"][0]==253 and after["counts"][2]==2,"delta version/dedup")
        apply(raw,expected,"WARM_NOOP")
        need(read()==new and inventory()==after,"replay regressed pointers")
        # Old bytes with a new capture time are not the old receipt; source
        # generation regression must fail and leave the newest last-good.
        old=json.loads(raw);old["captured_at"]=json.loads(delta)["captured_at"]
        bad=canonical(old)
        if bad!=raw:
            apply(bad,sha(bad),"HOLD_SOURCE_REGRESSION")
        need(read()==new and inventory()==after,"source regression changed data")
        print("SOURCE_DELTA_DEDUP_LAST_GOOD_OK",flush=True)

    def cleanup(self):
        # Only labelled fresh synthetic resources, never global prune.
        for cid in self.engine("ps","-aq","--filter","label=wokker.warmup.project="+self.project).decode().split():
            self.engine("rm","-f","-v",cid)
        if self.engine("volume","ls","-q","--filter","label=wokker.warmup.project="+self.project).strip():
            self.engine("volume","rm",self.volume)
        for tag,ident in reversed(list(self.tags.values())):
            public.check_label(self.cfg,tag,ident);self.engine("image","rm",tag)
        need(not self.engine("ps","-aq","--filter","label=wokker.warmup.project="+self.project).strip()
             and not self.engine("volume","ls","-q","--filter","label=wokker.warmup.project="+self.project).strip(),"cleanup")

def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--synthetic":raise SystemExit("OFF")
    rev=sys.argv[-1];state=Path(os.path.abspath(sys.argv[2]))
    need(state==state.resolve(),"canonical prior state")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="core-warmup-cfg-") as cfg:
        cfg=Path(cfg);public.verify_source(rev);public.exact_engine(cfg)
        need({n for _,n in socket.if_nameindex()}=={"lo"} and
             os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"),"private network")
        need(public.docker(cfg,"info","--format","{{.CgroupVersion}}").strip()==b"2","cgroup v2")
        need(public.git("cat-file","-t",KERNEL).strip()==b"commit","prior kernel")
        for name in ("run.py","fixture.py","replay.py","replay.sql"):
            p=HERE/name;need(not p.is_symlink() and p.read_bytes()==public.read(rev,p.relative_to(REPO).as_posix()),"exact source")
        available=next(int(x.split()[1]) for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable:"))
        need(available>=2*1024**2 and shutil.disk_usage("/tmp").free>2*1024**3,"resource headroom")
        portal=prior(state,cfg)
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="core-warmup-",dir="/dev/shm") as root:
            lab=Lab(cfg,Path(root),portal,rev)
            try:lab.prepare();lab.fixture()
            finally:lab.cleanup()
        need(prior(state,cfg)==portal,"prior image unchanged")
    print("CORE_WARMUP_SYNTHETIC_CLEAN_EXIT; live iiko and consumers OFF",flush=True)

if __name__=="__main__":main()
