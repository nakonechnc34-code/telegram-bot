"""Complete common synthetic read-only profile: Control, Tabell and Orders."""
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
spec=importlib.util.spec_from_file_location("tabell_profile",REPO/"tests/module_tabell_read_off/run.py")
tabell=importlib.util.module_from_spec(spec);spec.loader.exec_module(tabell)
control=tabell.control;base=tabell.base;public=tabell.public;need=tabell.need;once=tabell.once
ORDERS="cd2552b0eba2d96b2e7c7552f6e9623ed0cabe8f"
TABELL_STAGE="b5e8534724dec1eb6934647af9eb9c43733fb183"
SQL=("054_supplier_orders.sql","055_procurement_item_blocks.sql","057_procurement_dispatch.sql",
     "059_procurement_admin_workspace.sql","060_procurement_territory_matrix.sql",
     "061_procurement_order_cancellation.sql","062_procurement_replacement_orders.sql")

def materials():
    acl=control.read(ORDERS,"tests/test_orders_reader_pg17.py")
    contract=("import asyncpg\nfrom contextlib import contextmanager\n"
              "@contextmanager\ndef denied():\n    try:yield\n    except asyncpg.InsufficientPrivilegeError:return\n"
              "    raise AssertionError('ACL unexpectedly allowed')\n"
              +acl[acl.index("READER="):acl.index("def test_orders_reader_pg17")])
    contract=once(contract,'=="ci"','=="fixture_admin"')
    contract=once(contract,'"SET ROLE ci"','"SET ROLE fixture_admin"')
    contract=once(contract,"with pytest.raises(asyncpg.InsufficientPrivilegeError):","with denied():")
    source={"orders_contract.py":contract.encode(),"orders_peer.py":(HERE/"orders_peer.py").read_bytes(),
            "seed_orders.py":(HERE/"seed_orders.py").read_bytes(),"check_orders.py":(HERE/"check_orders.py").read_bytes()}
    route=control.read(public.AUTH,"routes/procurement.py")
    route=once(route,'''        async with db.get_pool(request.app).acquire() as conn:
            async with conn.transaction():
                if is_supplier:
                    data = await supplier_operation(conn,token,action,body)
                else:
                    data = await operation(conn,user["user_id"],action,body,from_portal=portal_user is not None)''',
        '''        if portal_user is None or is_supplier:
            return web.Response(status=404,headers=NO_CACHE)
        from orders_peer import forward
        result,data = await forward(request,portal_user,action,body)
        return web.json_response(data,status=result,headers=NO_CACHE)''')
    source["patched_procurement.py"]=route.encode()
    for name in SQL:source[name]=public.read(ORDERS,"database/"+name)
    return source

class OrdersLab(tabell.TabellLab):
    def prepare(self):
        for name in ("orders","orders-peer"):
            p=self.keys/name;p.write_text(secrets.token_hex(32)+"\n");p.chmod(0o444)
        self.orders_material=materials();self.orders_adapted=False
        super().prepare()
        need(self.orders_adapted,"orders effective profile bound")

    def build(self,role,baseimg,dockerfile,source):
        if role=="portal":
            source=dict(source)
            portal=source["portal.py"].decode()
            portal=once(portal,"    mount(app)","    # No data-free module-entry endpoints in the three-reader profile.")
            portal=once(portal,'    register_control(app, Path("/lab/frontend"))',
                '''    register_control(app, Path("/lab/frontend"))
    from routes.portal_orders import register_orders
    from routes.portal_pilot import orders_allowed
    register_orders(app, Path("/lab/frontend"), orders_allowed)''')
            portal=once(portal,"        return await handler(request)",'''        # Exact Orders read actions; no invoice Lab, pages, legacy or write paths.
        if request.path.startswith(("/api/portal/order-invoices", "/portal-pilot/orders", "/api/orders")):
            return web.Response(status=404,headers=gate.HEADERS)
        if request.path.startswith("/api/portal/orders/") and (request.method!="POST" or request.path not in
                {"/api/portal/orders/"+a for a in ("setup","history","form","territory_queue","summary")}):
            return web.Response(status=404,headers=gate.HEADERS)
        return await handler(request)''')
            portal=once(portal,"        asyncio.run(control_seed.main())",
                        "        asyncio.run(control_seed.main())\n        import seed_orders\n        asyncio.run(seed_orders.main())")
            source["portal.py"]=portal.encode();source.update(self.orders_material)
            dockerfile+=("COPY orders_contract.py orders_peer.py seed_orders.py check_orders.py /lab/\n"
                         "COPY patched_procurement.py /lab/routes/procurement.py\n"
                         "COPY "+" ".join(SQL)+" /lab/orders-db/\n")
        elif role=="orders":
            baseimg=self.rows["portal"]
            dockerfile=("USER root\nRUN install -d -o 10007 -g 11007 -m 2750 /orders\n"
                        "COPY orders_peer.py contract.py /lab/\nUSER 10007:11007\n"
                        "ENTRYPOINT [\"python\",\"orders_peer.py\"]\nCMD [\"--synthetic\"]\n")
            source={"orders_peer.py":self.orders_material["orders_peer.py"],"contract.py":self.proof_contract}
        return super().build(role,baseimg,dockerfile,source)

    def compose(self,*args,**kw):
        if args==("config","--format","json") and not self.orders_adapted:
            path=self.root/"compose.json";config=json.loads(path.read_text());p=config["services"];t=p["orders"]
            need(t["network_mode"]=="none" and t["pull_policy"]=="never" and t["user"]=="10007:11007"
                 and t["volumes"]==["orders:/reader",str(self.keys/"empty")+":/etc/resolv.conf:ro"],"prior peer shape")
            t["volumes"]=["orders:/orders","pg:/var/run/postgresql:ro",
                str(self.keys/"empty")+":/etc/resolv.conf:ro",str(self.keys/"orders")+":/keys/orders:ro",
                str(self.keys/"orders-peer")+":/keys/orders-peer:ro"]
            t["mem_limit"]="256m";t["cpus"]=0.25
            t["healthcheck"]={"test":["CMD","python","-c",
                 "import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect('/orders/read.sock'); assert s.makefile().readline().strip()=='[403,null]'"],
                 "interval":"2s","timeout":"2s","retries":15}
            p["portal"]["volumes"].remove("orders:/peers/orders:ro")
            p["portal"]["volumes"]+=["orders:/orders:ro",str(self.keys/"orders-peer")+":/keys/orders-peer:ro"]
            p["init"]["volumes"]+=[str(self.keys/"orders")+":/keys/orders:ro"]
            path.write_text(json.dumps(config));self.orders_adapted=True
        return super().compose(*args,**kw)

    def inspect(self,role,created=False):
        if role not in ("portal","init","orders"):return super().inspect(role,created)
        if role=="orders":
            v=base.UIDS.pop("orders")
            try:result=base.Lab.inspect(self,role,created)
            finally:base.UIDS["orders"]=v
        else:result=base.Lab.inspect(self,role,created)
        row,=json.loads(self.engine("inspect",self.cids[role]));mounts=row["Mounts"]
        binds={Path(m["Source"]).name for m in mounts if m["Type"]=="bind"}
        if role=="orders":
            need(row["Config"]["User"]=="10007:11007" and binds=={"empty","orders","orders-peer"}
                 and {(m["Name"],m["Destination"],m["RW"]) for m in mounts if m["Type"]=="volume"}==
                 {(self.project+"_orders","/orders",True),(self.project+"_pg","/var/run/postgresql",False)},"Orders keys/mounts")
        else:
            need(binds==({"auth","session","tls.crt","tls.key","empty","control-peer","tabell-peer","orders-peer"} if role=="portal"
                         else {"admin","login","auth","empty","control","tabell","orders"}),"central/init keys")
        return result

    def orders_sql(self,sql):
        return self.engine("exec","-i",self.cids["db"],"sh","-ec",
            'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d orders_reader_ci',
            input=sql.encode())

    def exercise(self):
        for role in ("db","init","control","tabell","orders","portal"):self.start(role)
        self.engine("exec",self.cids["orders"],"sh","-ec",
            'test "$(ls /keys | xargs)" = "orders orders-peer"; test "$(ls /sys/class/net)" = lo; test ! -s /etc/resolv.conf; test "$(stat -c %a /orders/read.sock)" = 660')
        need(self.sql("SELECT NOT has_database_privilege('orders_ci_reader',current_database(),'CONNECT') AND NOT has_database_privilege('pilot_auth','orders_reader_ci','CONNECT')").strip()==b"t","auth/reader cross DB")
        def running():return {r:self.inspect(r) for r in ("db","portal","control","tabell","orders")}
        before=running()
        def digest():
            return [self.orders_sql(f"SELECT md5(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text)) FROM {name} t")
                    for name in ("procurement_orders","procurement_batches","procurement_adjustments")]
        original=digest()
        client=sp.Popen(["docker","--config",str(self.cfg),"--host=unix:///var/run/docker.sock",
              "exec","-i",self.cids["portal"],"python","check_orders.py","--synthetic"],
              stdin=sp.PIPE,stdout=sp.PIPE,env=public.ENV)
        try:
            def expect(value,send=None):
                if send is not None:client.stdin.write(send);client.stdin.flush()
                need(select.select([client.stdout],[],[],40)[0],"orders test timeout")
                output=client.stdout.readline().decode().strip()
                need(output==value,"orders test result");print(output,flush=True)
            expect("ORDERS_ACTUAL_LIST_DETAIL_ROLE_OK",(self.keys/"login").read_bytes())
            self.engine("stop","-t","5",self.cids["orders"])
            expect("DOWN_OK",b"down\n")
            self.start("orders");expect("UP_OK",b"up\n")
            after=running()
            need(before.pop("orders")!=after.pop("orders") and before==after,"neighbor changed")
            self.orders_sql("UPDATE restaurants SET territory_manager_id=987103 WHERE key='orders-ci-extra'")
            self.sql("UPDATE users SET position='Тайный гость' WHERE user_id=987105")
            expect("MOVED_OK",b"moved\n")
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
        need(digest()==original,"order rows changed")
        print("ORDERS_ACTUAL_READ_ISOLATED_OK; actual Control and Tabell same owner cookie; invoices HOLD",flush=True)

def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--synthetic":raise SystemExit("OFF")
    rev=sys.argv[-1];state=Path(os.path.abspath(sys.argv[2]))
    need(state==state.resolve(),"canonical prior state")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="module-orders-cfg-") as cfg:
        cfg=Path(cfg);base.guard(cfg,rev);rows=base.prior(state,cfg)
        for pin in (control.CONTROL,control.ACL,control.PROOF,control.ENTRY,tabell.TABELL,tabell.CONTROL_STAGE,ORDERS,TABELL_STAGE):
            need(public.git("cat-file","-t",pin).strip()==b"commit","prior object")
        for prior,folder,names in ((tabell.CONTROL_STAGE,"module_control_read_off",("run.py","seed.py","check_reader.py")),
                                  (TABELL_STAGE,"module_tabell_read_off",("run.py","tabell_peer.py","seed_tabell.py","check_tabell.py"))):
            for name in names:
                path=REPO/"tests"/folder/name
                need(path.read_bytes()==public.read(prior,path.relative_to(REPO).as_posix()),"exact prior helper")
        for route in ("routes/procurement.py","routes/portal_orders.py","routes/portal_pilot.py"):
            need(public.git("rev-parse",ORDERS+":"+route)==public.git("rev-parse",public.AUTH+":"+route),"prior Orders route blob")
        for name in ("run.py","orders_peer.py","seed_orders.py","check_orders.py"):
            p=HERE/name
            need(not p.is_symlink() and p.read_bytes()==public.read(rev,p.relative_to(REPO).as_posix()),"new source")
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="module-orders-",dir="/dev/shm") as root:
            lab=OrdersLab(cfg,Path(root),rows,rev)
            try:lab.prepare();lab.exercise()
            finally:lab.cleanup()
        need(base.prior(state,cfg)==rows,"prior changed")
    print("ALL_THREE_MODULE_READ_CLEAN_EXIT",flush=True)

if __name__=="__main__":main()
