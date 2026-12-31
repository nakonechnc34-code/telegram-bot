"""Add two actual Tabell routes to the source-only #968 Control/entry profile."""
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
spec=importlib.util.spec_from_file_location("control_profile",REPO/"tests/module_control_read_off/run.py")
control=importlib.util.module_from_spec(spec);spec.loader.exec_module(control)
base=control.base;public=control.public;need=control.need
TABELL="71366717654cac9469c4da84893ee069ce2847e6"
CONTROL_STAGE="ce0531f5cd869b7e9f000ac5beb825447b5818cf"
DIRECTORY="/api/portal/timesheet/restaurants"
WORKSPACE="/api/timesheet/workspace"
once=control.once

def materials():
    acl=control.read(TABELL,"tests/test_tabell_directory_reader_pg17.py")
    contract=("import asyncpg,psycopg2\nfrom psycopg2 import errors\nfrom contextlib import contextmanager\n"
              "@contextmanager\ndef denied():\n    try:yield\n    except errors.InsufficientPrivilege:return\n"
              "    raise AssertionError('ACL unexpectedly allowed')\n"
              +acl[acl.index("READER="):acl.index("def test_tabell_directory_reader_pg17")])
    contract=once(contract,'=="ci"','=="fixture_admin"')
    contract=once(contract,'"SET ROLE ci"','"SET ROLE fixture_admin"')
    contract=once(contract,"psycopg2.connect(DSN,user=READER,password=password)",
                  'psycopg2.connect(host="/var/run/postgresql",dbname=SCHEMA,user=READER,password=password)')
    contract=once(contract,"with pytest.raises(errors.InsufficientPrivilege):","with denied():")
    source={"tabell_contract.py":contract.encode(),"tabell_peer.py":(HERE/"tabell_peer.py").read_bytes(),
            "seed_tabell.py":(HERE/"seed_tabell.py").read_bytes(),"check_tabell.py":(HERE/"check_tabell.py").read_bytes(),
            "tabell_workspace.sql":public.read(TABELL,"database/027_timesheet_workspace_settings.sql")}
    portal=control.read(public.AUTH,"routes/portal_timesheet.py")
    source["patched_portal_timesheet.py"]=once(portal,"            rows = await _run(_sync_timesheet_restaurants, user)",
        '''            from tabell_peer import forward
            status, rows = await forward(request, user)
            if status != 200:
                return _response({"error":"Табель недоступен."}, status)''').encode()
    original=control.read(public.AUTH,"routes/timesheet.py")
    source["patched_timesheet.py"]=once(original,"    result=await _run(_sync_workspace_settings,user,change)",
        '''    if request.method != "GET" or change is not None:
        return web.Response(status=404)
    from tabell_peer import forward
    status,result=await forward(request,user)
    if status != 200:
        return web.json_response({"error":"Табель недоступен."},status=status,headers={"Cache-Control":"no-store"})''').encode()
    return source

class TabellLab(control.ControlLab):
    def prepare(self):
        for name in ("tabell","tabell-peer"):
            p=self.keys/name;p.write_text(secrets.token_hex(32)+"\n");p.chmod(0o444)
        self.tabell_material=materials();self.profile_adapted=False
        super().prepare()
        need(self.profile_adapted,"tabell effective profile bound")

    def build(self,role,baseimg,dockerfile,source):
        if role=="portal":
            source=dict(source)
            self.proof_contract=source["contract.py"]
            portal=source["portal.py"].decode()
            portal=once(portal,"    register_control(app, Path(\"/lab/frontend\"))",
                '''    register_control(app, Path("/lab/frontend"))
    from routes.portal_timesheet import register_timesheet
    from routes.timesheet import handle_workspace_settings
    register_timesheet(app, Path("/lab/frontend"))
    app.router.add_get("/api/timesheet/workspace",handle_workspace_settings,allow_head=False)''')
            portal=once(portal,"        return await handler(request)",'''        # Exact two read routes only. Boundary already denied all client
        # X-Wokker-* headers. Form trusted marker server-side after live auth.
        if request.path.startswith(("/api/timesheet/", "/api/portal/timesheet/", "/portal-pilot/timesheet")):
            if (request.method,request.path) not in {("POST","/api/portal/timesheet/restaurants"),
                                                     ("GET","/api/timesheet/workspace")}:
                return web.Response(status=404,headers=gate.HEADERS)
            if request.path=="/api/timesheet/workspace":
                from routes.portal_session import get_portal_session_user
                if await get_portal_session_user(request) is None:
                    return web.Response(status=401,headers=gate.HEADERS)
                from multidict import CIMultiDict
                headers=CIMultiDict(request.headers)
                headers["X-Wokker-Portal"]="timesheet"
                request=request.clone(headers=headers)
        return await handler(request)''')
            portal=once(portal,"        asyncio.run(control_seed.main())",
                        "        asyncio.run(control_seed.main())\n        import seed_tabell\n        asyncio.run(seed_tabell.main())")
            source["portal.py"]=portal.encode()
            source["gateway.py"]=once(source["gateway.py"].decode(),'UIDS = {"tabell": 10006, "orders": 10007}',
                                      'UIDS = {"orders": 10007}').encode()
            source.update(self.tabell_material)
            dockerfile+=("COPY tabell_contract.py tabell_peer.py seed_tabell.py check_tabell.py tabell_workspace.sql /lab/\n"
                         "COPY patched_portal_timesheet.py /lab/routes/portal_timesheet.py\n"
                         "COPY patched_timesheet.py /lab/routes/timesheet.py\n")
        elif role=="tabell":
            baseimg=self.rows["portal"]
            dockerfile=("USER root\nRUN install -d -o 10006 -g 11006 -m 2750 /tabell\n"
                        "COPY tabell_peer.py contract.py /lab/\nUSER 10006:11006\n"
                        "ENTRYPOINT [\"python\",\"tabell_peer.py\"]\nCMD [\"--synthetic\"]\n")
            source={"tabell_peer.py":self.tabell_material["tabell_peer.py"],"contract.py":self.proof_contract}
        return super().build(role,baseimg,dockerfile,source)

    def compose(self,*args,**kw):
        # The parent prepares the isolated six-service JSON first, then validates
        # effective Compose config before creating ANY container. Adapt only
        # that fresh synthetic profile, at the exact pre-create config call.
        if args==("config","--format","json") and not self.profile_adapted:
            path=self.root/"compose.json";p=json.loads(path.read_text())["services"]
            t=p["tabell"]
            need(t["network_mode"]=="none" and t["pull_policy"]=="never" and t["user"]=="10006:11006"
                 and t["volumes"]==["tabell:/reader",str(self.keys/"empty")+":/etc/resolv.conf:ro"],"prior peer shape")
            config=json.loads(path.read_text());p=config["services"];t=p["tabell"]
            t["volumes"]=["tabell:/tabell","pg:/var/run/postgresql:ro",
                str(self.keys/"empty")+":/etc/resolv.conf:ro",str(self.keys/"tabell")+":/keys/tabell:ro",
                str(self.keys/"tabell-peer")+":/keys/tabell-peer:ro"]
            t["mem_limit"]="256m";t["cpus"]=0.25
            t["healthcheck"]={"test":["CMD","python","-c",
                 "import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect('/tabell/read.sock'); assert s.makefile().readline().strip()=='[403,null]'"],
                 "interval":"2s","timeout":"2s","retries":15}
            p["portal"]["volumes"].remove("tabell:/peers/tabell:ro")
            p["portal"]["volumes"]+=["tabell:/tabell:ro",str(self.keys/"tabell-peer")+":/keys/tabell-peer:ro"]
            p["init"]["volumes"]+=[str(self.keys/"tabell")+":/keys/tabell:ro"]
            path.write_text(json.dumps(config));self.profile_adapted=True
        return super().compose(*args,**kw)

    def inspect(self,role,created=False):
        if role not in ("portal","init","tabell"):return super().inspect(role,created)
        if role=="tabell":
            v=base.UIDS.pop("tabell")
            try:result=base.Lab.inspect(self,role,created)
            finally:base.UIDS["tabell"]=v
        else:result=base.Lab.inspect(self,role,created)
        row,=json.loads(self.engine("inspect",self.cids[role]));mounts=row["Mounts"]
        binds={Path(m["Source"]).name for m in mounts if m["Type"]=="bind"}
        if role=="tabell":
            need(row["Config"]["User"]=="10006:11006" and binds=={"empty","tabell","tabell-peer"}
                 and {(m["Name"],m["Destination"],m["RW"]) for m in mounts if m["Type"]=="volume"}==
                 {(self.project+"_tabell","/tabell",True),(self.project+"_pg","/var/run/postgresql",False)},"Tabell keys/mounts")
        else:
            need(binds==({"auth","session","tls.crt","tls.key","empty","control-peer","tabell-peer"} if role=="portal"
                         else {"admin","login","auth","empty","control","tabell"}),"central/init keys")
        return result

    def tabell_sql(self,sql):
        return self.engine("exec","-i",self.cids["db"],"sh","-ec",
            'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d tabell_reader_ci',
            input=sql.encode())

    def exercise(self):
        for role in ("db","init","control","tabell","orders","portal"):self.start(role)
        self.engine("exec",self.cids["tabell"],"sh","-ec",
            'test "$(ls /keys | xargs)" = "tabell tabell-peer"; test "$(ls /sys/class/net)" = lo; test ! -s /etc/resolv.conf; test "$(stat -c %a /tabell/read.sock)" = 660')
        need(self.sql("SELECT NOT has_database_privilege('tabell_ci_reader',current_database(),'CONNECT') AND NOT has_database_privilege('pilot_auth','tabell_reader_ci','CONNECT')").strip()==b"t","auth/reader cross DB")
        def running():return {r:self.inspect(r) for r in ("db","portal","control","tabell","orders")}
        before=running()
        original=self.tabell_sql("SELECT md5(to_jsonb(s)::text) FROM timesheet_workspace_settings s")
        client=sp.Popen(["docker","--config",str(self.cfg),"--host=unix:///var/run/docker.sock",
              "exec","-i",self.cids["portal"],"python","check_tabell.py","--synthetic"],
              stdin=sp.PIPE,stdout=sp.PIPE,env=public.ENV)
        try:
            def expect(value,send=None):
                if send is not None:client.stdin.write(send);client.stdin.flush()
                need(select.select([client.stdout],[],[],40)[0],"tabell test timeout")
                output=client.stdout.readline().decode().strip()
                need(output==value,"tabell test result");print(output,flush=True)
            expect("TABELL_ACTUAL_DIRECTORY_WORKSPACE_ROLE_OK",(self.keys/"login").read_bytes())
            self.engine("stop","-t","5",self.cids["tabell"])
            expect("DOWN_OK",b"down\n")
            self.start("tabell");expect("UP_OK",b"up\n")
            after=running()
            need(before.pop("tabell")!=after.pop("tabell") and before==after,"neighbor changed")
            self.tabell_sql("UPDATE restaurants SET territory_manager_id=1 WHERE key='tabell-a'")
            self.sql("UPDATE users SET position='Тайный гость' WHERE user_id=29")
            expect("MOVED_OK",b"moved\n")
            self.engine("exec",self.cids["tabell"],"touch","/tmp/pause")
            expect("START_OK",b"start\n")
            self.engine("exec",self.cids["tabell"],"sh","-ec",
                'for i in $(seq 1 80); do test ! -f /tmp/waiting || exit 0; sleep .05; done; exit 1')
            expect("LOGOUT_OK",b"logout\n")
            self.engine("exec",self.cids["tabell"],"rm","/tmp/pause")
            expect("REVOKED_OK",b"revoked\n")
            client.stdin.close()
            need(client.wait(timeout=10)==0,"client exit")
        finally:
            if client.poll() is None:client.kill();client.wait(timeout=10)
        need(self.tabell_sql("SELECT md5(to_jsonb(s)::text) FROM timesheet_workspace_settings s")==original,
             "workspace changed")
        print("TABELL_ACTUAL_READ_ISOLATED_OK; Control neighbor actual; Orders entry probe; invoices HOLD",flush=True)

def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--synthetic":raise SystemExit("OFF")
    rev=sys.argv[-1];state=Path(os.path.abspath(sys.argv[2]))
    need(state==state.resolve(),"canonical prior state")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="module-tabell-cfg-") as cfg:
        cfg=Path(cfg);base.guard(cfg,rev);rows=base.prior(state,cfg)
        for pin in (control.CONTROL,control.ACL,control.PROOF,control.ENTRY,TABELL,CONTROL_STAGE):
            need(public.git("cat-file","-t",pin).strip()==b"commit","prior object")
        for path in (REPO/"tests/module_control_read_off/run.py",REPO/"tests/module_control_read_off/seed.py",
                     REPO/"tests/module_control_read_off/check_reader.py"):
            need(path.read_bytes()==public.read(CONTROL_STAGE,path.relative_to(REPO).as_posix()),"exact #968 helper")
        for route in ("routes/timesheet.py","routes/portal_timesheet.py"):
            need(public.git("rev-parse",TABELL+":"+route)==public.git("rev-parse",public.AUTH+":"+route),"prior route blob")
        for name in ("run.py","tabell_peer.py","seed_tabell.py","check_tabell.py"):
            p=HERE/name
            need(not p.is_symlink() and p.read_bytes()==public.read(rev,p.relative_to(REPO).as_posix()),"new source")
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="module-tabell-",dir="/dev/shm") as root:
            lab=TabellLab(cfg,Path(root),rows,rev)
            try:lab.prepare();lab.exercise()
            finally:lab.cleanup()
        need(base.prior(state,cfg)==rows,"prior changed")
    print("TABELL_MODULE_CLEAN_EXIT",flush=True)

if __name__=="__main__":main()
