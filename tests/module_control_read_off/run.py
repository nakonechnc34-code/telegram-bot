"""Actual synthetic CONTROL reader on the proven #967 closed source-only operator."""
from copy import deepcopy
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

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
spec=importlib.util.spec_from_file_location("entry_base",REPO/"tests/module_entry_off/run.py")
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
public=base.public
need=public.need
CONTROL="470d78fcda2a94066405937d7e819b0e598106b2"
ACL="b0d2d29fa7890c777cac193dfc4dcb5fefc7844b"
PROOF="825fbef6f8a6336895d89b00382fa07f40c13e27"
ENTRY="b64192000dd50ecd00f7d9940e07c7227afda338"
SQL=("008_control_templates.sql","009_control_checks.sql","014_control_photos.sql",
     "016_control_guest.sql","027_control_report_management.sql","028_control_self_start.sql")

def once(s,old,new):
    need(s.count(old)==1,"pinned source interface")
    return s.replace(old,new)

def read(rev,path):return public.read(rev,path).decode()

def source_material():
    # Reuse actual projection/ACL and one-shot protocol; never import the old
    # CI test harness or Pillow. Only substitution is equivalent stdlib raises.
    acl=read(ACL,"tests/test_control_reader_pg17.py")
    proof=read(PROOF,"tests/test_control_private_read_contract.py")
    contract=("import hashlib,hmac,json,asyncpg\nfrom contextlib import contextmanager\n"
              "@contextmanager\ndef denied():\n    try:yield\n    except asyncpg.InsufficientPrivilegeError:return\n"
              "    raise AssertionError('ACL unexpectedly allowed')\n"
              +acl[acl.index("READER ="):acl.index("def test_control_reader_pg17")]
              +proof[proof.index("def make_proof"):proof.index("def test_control_private")])
    contract=once(contract,'== "ci"','== "fixture_admin"')
    contract=once(contract,'"SET ROLE ci"','"SET ROLE fixture_admin"')
    contract=once(contract,"with pytest.raises(asyncpg.InsufficientPrivilegeError):","with denied():")
    fixture=read(CONTROL,"tests/control_off/control_fixture.py")
    seed_body=fixture[fixture.index("async def seed("):fixture.index("async def main(")]
    service=("from pathlib import Path\nDB='sales_history_auth_fixture'\nROLES={'admin':'fixture_admin'}\n"
             "SOCKET='/var/run/postgresql'\ndef secret(name):\n"
             "    assert name in ('admin','control','control-peer')\n"
             "    value=(Path('/keys')/name).read_text().strip()\n"
             "    assert len(value)==64 and all(c in '0123456789abcdef' for c in value)\n    return value\n")
    peer=read(CONTROL,"tests/control_off/control_peer.py")
    peer=once(peer,"writer.write(encode(result) + b\"\\n\")",
              "while Path('/tmp/pause').exists():\n                        Path('/tmp/waiting').touch()\n                        await asyncio.sleep(.025)\n                    writer.write(encode(result) + b\"\\n\")")
    # Existing route auth, mobile/desktop scope/body parsing and SQL functions are
    # unchanged. Only the final DB call is forwarded to the isolated reader.
    route=read(public.AUTH,"routes/portal_control.py")
    route=once(route,'''            async with db.get_pool(request.app).acquire() as conn:
                return await reader(conn, user, scope, body)''','''            from control_peer import forward
            result = await forward(request, user, scope, body)
            latest = await get_portal_session_user(request)
            if latest is None:
                return _response({"error": "Войди через рабочий портал."}, 401)
            if any(latest.get(k) != user.get(k) for k in ("user_id", "position", "is_admin", "is_super_admin",
                    "permissions", "is_fired", "restaurant_key")):
                return _response({"error": "Control недоступен."}, 403)
            return result''')
    portal=read(public.AUTH,"tests/central_entry_off/portal.py")
    portal=once(portal,'gate.mount(app, gate.Approval(99, "own", date(2001, 1, 1)))',
        '''from gateway import mount
    from routes.portal_control import register_control
    mount(app)
    register_control(app, Path("/lab/frontend"))
    # Pages and all standalone/legacy/write endpoints remain outside this
    # narrow actual registry/report listener.
    assert "app" not in sys.modules''')
    portal=once(portal,"status = gate.boundary(request)",'''status = gate.boundary(request)
        if request.path.startswith(("/portal-pilot/control", "/control/reports")):
            return web.Response(status=404, headers=gate.HEADERS)''')
    portal=once(portal,"        seed()","        seed()\n        import asyncio, control_seed\n        asyncio.run(control_seed.main())")
    gateway=read(ENTRY,"tests/module_entry_off/gateway.py")
    gateway=once(gateway,'UIDS = {"control": 10005, "tabell": 10006, "orders": 10007}',
                 'UIDS = {"tabell": 10006, "orders": 10007}')
    shared={"contract.py":contract.encode(),"services.py":service.encode(),"control_peer.py":peer.encode()}
    portal_files={**shared,"portal.py":portal.encode(),"gateway.py":gateway.encode(),
                  "control_seed.py":(HERE/"seed.py").read_bytes(),
                  "control_fixture.py":("import asyncpg\nfrom pathlib import Path\nimport contract\n"
                    "from services import DB, SOCKET, secret\n"+seed_body).encode(),
                  "patched_route.py":route.encode(),"check_reader.py":(HERE/"check_reader.py").read_bytes()}
    for name in SQL:portal_files[name]=public.read(CONTROL,"database/"+name)
    return portal_files,shared

class ControlLab(base.Lab):
    def prepare(self):
        portal_files,reader_files=source_material()
        for name in ("control","control-peer"):
            p=self.keys/name;p.write_text(secrets.token_hex(32)+"\n");p.chmod(0o444)
        self.build("portal",self.rows["portal"],
            "COPY portal.py gateway.py control_seed.py control_fixture.py contract.py services.py control_peer.py check_reader.py /lab/\n"
            "COPY patched_route.py /lab/routes/portal_control.py\nCOPY "+" ".join(SQL)+" /lab/database/\n",
            portal_files)
        self.images["init"]=self.images["portal"]
        self.build("control",self.rows["portal"],
            "USER root\nRUN install -d -o 10005 -g 11005 -m 2750 /ctrl\n"
            "COPY contract.py services.py control_peer.py /lab/\nUSER 10005:11005\n"
            "ENTRYPOINT [\"python\",\"control_peer.py\"]\nCMD [\"2\"]\n",reader_files)
        for module in ("tabell","orders"):
            uid=base.UIDS[module];gid=uid+1000
            self.build(module,self.rows["probe"],
                f"USER root\nRUN chown {uid}:{gid} /reader && chmod 2750 /reader\nCOPY peer.py /lab/peer.py\n"
                f"USER {uid}:{gid}\nENTRYPOINT [\"python\",\"-I\",\"peer.py\"]\nCMD [\"{module}\"]\n",
                {"peer.py":public.read(ENTRY,"tests/module_entry_off/peer.py")})
        original=json.loads((public.HERE/"compose.json").read_text())
        s=original["services"]
        profile={"services":{k:deepcopy(s[k]) for k in ("db","init","portal")},
                 "volumes":{"pg":{},"control":{},"tabell":{},"orders":{}}}
        p=profile["services"]
        p["portal"]["volumes"]=[m for m in p["portal"]["volumes"] if m!="ipc:/reader:ro"]
        p["portal"]["group_add"]=[str(uid+1000) for uid in base.UIDS.values()]
        p["portal"]["volumes"]+=["control:/ctrl:ro","${SECRETS}/control-peer:/keys/control-peer:ro"]
        p["init"]["volumes"]+=["${SECRETS}/control:/keys/control:ro"]
        for module in ("tabell","orders"):
            uid=base.UIDS[module]
            p[module]=deepcopy(s["probe"])
            p[module]["volumes"]=[module+":/reader","${SECRETS}/empty:/etc/resolv.conf:ro"]
            p[module]["user"]=f"{uid}:{uid+1000}"
            p[module]["mem_limit"]="128m";p[module]["cpus"]=0.25
            p["portal"]["volumes"].append(module+":/peers/"+module+":ro")
        p["control"]=deepcopy(s["probe"])
        p["control"]["volumes"]=["control:/ctrl","pg:/var/run/postgresql:ro",
            "${SECRETS}/empty:/etc/resolv.conf:ro","${SECRETS}/control:/keys/control:ro",
            "${SECRETS}/control-peer:/keys/control-peer:ro"]
        p["control"]["user"]="10005:11005"
        p["control"]["environment"]={"WOKKER_VPS_SYNTHETIC":"1"}
        p["control"]["healthcheck"]={"test":["CMD","python","-c",
            "import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect('/ctrl/read.sock'); assert s.makefile().readline().strip()=='[403,{}]'"],
            "interval":"2s","timeout":"2s","retries":15}
        for role,service in p.items():
            service["image"]=self.images[role]["tag"]
            service["volumes"]=[m.replace("${SECRETS}",str(self.keys)) for m in service.get("volumes",[])]
            need(service["network_mode"]=="none" and service["pull_policy"]=="never" and
                 not {"ports","build","networks","env_file","privileged"}&service.keys(),"private compose")
        (self.root/"compose.json").write_text(json.dumps(profile))
        effective=json.loads(self.compose("config","--format","json"))
        need(set(effective["services"])==set(p),"service set")
        for role,service in effective["services"].items():
            need(service["network_mode"]=="none" and service["pull_policy"]=="never" and
                 not service.get("ports") and not service.get("build") and not service.get("privileged"),"effective profile")
        # Same checked create/start separation proven on actual Debian Compose 2.26.
        self.compose("up","--pull","never","--no-build","--no-start")
        for role in p:
            cid=self.compose("ps","-a","-q",role).decode().strip()
            need(re.fullmatch("[a-f0-9]{64}",cid),"container ID")
            self.cids[role]=cid
            self.inspect(role,created=True)

    def inspect(self,role,created=False):
        if role!="control":
            result=super().inspect(role,created)
            if role in ("portal","init"):
                row,=json.loads(self.engine("inspect",self.cids[role]))
                binds={Path(m["Source"]).name for m in row["Mounts"] if m["Type"]=="bind"}
                need(binds==({"auth","session","tls.crt","tls.key","empty","control-peer"} if role=="portal"
                             else {"admin","login","auth","empty","control"}),"central/init secret separation")
            return result
        # Reuse base common immutable ID/confinement/mount checks, then require
        # the distinct reader mounts instead of the data-free control peer.
        original=base.UIDS.pop("control")
        try:result=super().inspect(role,created)
        finally:base.UIDS["control"]=original
        row,=json.loads(self.engine("inspect",self.cids[role]))
        mounts=row["Mounts"]
        need(row["Config"]["User"]=="10005:11005" and
             {(m["Name"],m["Destination"],m["RW"]) for m in mounts if m["Type"]=="volume"}==
             {(self.project+"_control","/ctrl",True),(self.project+"_pg","/var/run/postgresql",False)}
             and {(Path(m["Source"]).name,m["Destination"],m["RW"]) for m in mounts if m["Type"]=="bind"}==
             {("empty","/etc/resolv.conf",False),("control","/keys/control",False),
              ("control-peer","/keys/control-peer",False)},"reader mounts/keys")
        return result

    def control_sql(self,sql):
        return self.engine("exec","-i",self.cids["db"],"sh","-ec",
            'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d control_reader_ci',
            input=sql.encode())

    def exercise(self):
        for role in ("db","init","control","tabell","orders","portal"):self.start(role)
        self.engine("exec",self.cids["control"],"sh","-ec",
            'test "$(ls /keys | xargs)" = "control control-peer"; test "$(ls /sys/class/net)" = lo; test ! -s /etc/resolv.conf; test "$(stat -c %a /ctrl/read.sock)" = 660')
        # ACL is independently tested inside exact #955 seed, including GUC off,
        # unauthorized schema, cross-DB, role escalation, and write negatives.
        need(self.sql("SELECT NOT has_database_privilege('control_ci_reader',current_database(),'CONNECT') AND NOT has_database_privilege('pilot_auth','control_reader_ci','CONNECT')").strip()==b"t","cross DB ACL")
        def running():return {r:self.inspect(r) for r in ("db","portal","control","tabell","orders")}
        before=running()
        original=self.control_sql("SELECT md5(string_agg(to_jsonb(c)::text,'|' ORDER BY id)) FROM control_checks c")
        client=sp.Popen(["docker","--config",str(self.cfg),"--host=unix:///var/run/docker.sock",
              "exec","-i",self.cids["portal"],"python","check_reader.py","--synthetic"],
              stdin=sp.PIPE,stdout=sp.PIPE,env=public.ENV)
        try:
            def expect(value,send=None):
                if send is not None:client.stdin.write(send);client.stdin.flush()
                need(select.select([client.stdout],[],[],40)[0],"reader test timeout")
                output=client.stdout.readline().decode().strip()
                need(output==value,"reader test result");print(output,flush=True)
            expect("CONTROL_ACTUAL_REGISTRY_REPORT_ROLE_OK",(self.keys/"login").read_bytes())
            self.engine("stop","-t","5",self.cids["control"])
            expect("DOWN_OK",b"down\n")
            self.start("control");expect("UP_OK",b"up\n")
            after=running()
            need(before.pop("control")!=after.pop("control") and before==after,"neighbor changed")
            self.control_sql("UPDATE restaurants SET territory_manager_id=1 WHERE key='f01'")
            self.sql("UPDATE users SET position='Тайный гость' WHERE user_id=27")
            expect("MOVED_OK",b"moved\n")
            self.sql("DELETE FROM web_sessions WHERE user_id=2")
            self.engine("exec",self.cids["control"],"touch","/tmp/pause")
            expect("START_OK",b"start\n")
            self.engine("exec",self.cids["control"],"sh","-ec",
                'for i in $(seq 1 80); do test ! -f /tmp/waiting || exit 0; sleep .05; done; exit 1')
            expect("LOGOUT_OK",b"logout\n")
            self.engine("exec",self.cids["control"],"rm","/tmp/pause")
            expect("REVOKED_OK",b"revoked\n")
            client.stdin.close()
            need(client.wait(timeout=10)==0,"client exit")
        finally:
            if client.poll() is None:client.kill();client.wait(timeout=10)
        need(self.control_sql("SELECT md5(string_agg(to_jsonb(c)::text,'|' ORDER BY id)) FROM control_checks c")==original,
             "read-only check rows changed")
        print("CONTROL_ACTUAL_READ_ISOLATED_OK; Tabell/Orders only entry probes; invoices HOLD",flush=True)

def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--synthetic":raise SystemExit("OFF")
    rev=sys.argv[-1];state=Path(os.path.abspath(sys.argv[2]))
    need(state==state.resolve(),"canonical prior state")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="module-control-cfg-") as cfg:
        cfg=Path(cfg);base.guard(cfg,rev);rows=base.prior(state,cfg)
        for pin in (CONTROL,ACL,PROOF,ENTRY):
            need(public.git("cat-file","-t",pin).strip()==b"commit","missing prior source")
        for name in ("run.py","seed.py","check_reader.py"):
            p=HERE/name
            need(not p.is_symlink() and p.read_bytes()==public.read(rev,p.relative_to(REPO).as_posix()),"exact new source")
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="module-control-",dir="/dev/shm") as root:
            lab=ControlLab(cfg,Path(root),rows,rev)
            try:lab.prepare();lab.exercise()
            finally:lab.cleanup()
        need(base.prior(state,cfg)==rows,"prior changed")
    print("CONTROL_MODULE_CLEAN_EXIT",flush=True)

if __name__=="__main__":main()
