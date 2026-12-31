"""Actual PG17 source schema, original workbook parser and peer target role."""
from datetime import datetime,timedelta,timezone,date
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from deploy.sales_archive_private import source,projection
from deploy.sales_archive_private.common import need,digest,canonical,SYNTHETIC
from tests.central_history_armed import contract as prior

SOURCE="sales_history_source_secondary"
TARGET="sales_archive_groups_fixture"
KEY="fixture-Ю1"
NAME="Synthetic Place"
DAY="2001-01-01"


def must_hold(fn):
    try:fn()
    except Exception:return
    raise AssertionError("not held")


def main():
    need(len(sys.argv)==3 and os.geteuid()==0
         and {n for _,n in socket.if_nameindex()}=={"lo"}
         and os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"))
    stage=Path(sys.argv[1]);sock=Path(sys.argv[2])
    sys.path.insert(0,str(stage/"deploy/sales_history_pilot_off/legacy_review"))
    import local_runner as legacy
    # The pinned runner adds its sibling offline_operator to sys.path; resolve
    # the fixture's same-named synthetic_test from legacy_review instead.
    sys.path.insert(0,str(stage/"deploy/sales_history_pilot_off/legacy_review"))
    from local_runner_fixture import make_zip
    from synthetic_test import book
    os.environ.update(DATABASE_URL="postgresql://fixture@127.0.0.1:1/unreachable",
                      ADMIN_PASSWORD="fixture-only",PYTHON_DOTENV_DISABLED="1")
    cfg=stage/"docker-config";cfg.mkdir(exist_ok=True)
    docker=["docker","--config",str(cfg),"--host=unix:///var/run/docker.sock"]
    name="wokker-archive-groups-"+secrets.token_hex(8)
    def cmd(*a,**kw):
        return sp.run(docker+list(a),stdout=sp.PIPE,check=True,timeout=60,**kw).stdout
    image="archive-groups-pg:ci"
    cid=cmd("run","-d","--name",name,"--pull=never","--network","none",
        "--tmpfs=/var/lib/postgresql/data:rw,nosuid,nodev,size=512m",
        "--mount",f"type=bind,src={sock},dst={sock}",
        "-e","POSTGRES_USER=postgres","-e","POSTGRES_DB="+SOURCE,
        "-e","POSTGRES_PASSWORD=fixture_only","-e","POSTGRES_INITDB_ARGS=--auth-local=peer --auth-host=reject --data-checksums",
        image,"postgres","-c","listen_addresses=","-c","unix_socket_directories=/run/postgresql,"+str(sock),
        "-c","hba_file=/etc/archive-fixture/hba.conf","-c","ident_file=/etc/archive-fixture/ident.conf",
        "-c","log_statement=none","-c","log_min_error_statement=panic").decode().strip()
    try:
        import time
        for _ in range(60):
            if sp.run(docker+["exec",cid,"sh","-ec","test $(head -1 /var/lib/postgresql/data/postmaster.pid) = 1 && pg_isready -q -h "+str(sock)],
                stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0:break
            time.sleep(1)
        else:
            # This job is strictly synthetic; the isolated startup logs contain no real data.
            print(cmd("logs",cid).decode(errors="replace")[-3000:],flush=True)
            raise RuntimeError("HOLD PG ready")
        info=json.loads(cmd("inspect",cid))[0];need(info["HostConfig"]["NetworkMode"]=="none" and not info["HostConfig"]["PortBindings"])
        def sql(db,q):
            return cmd("exec","-i","--user","postgres",cid,"psql","-XqAtw","-v","ON_ERROR_STOP=1",
                "-h",str(sock),"-U","postgres","-d",db,input=q if type(q) is bytes else q.encode())
        sql(SOURCE,'''CREATE TABLE users(user_id bigint PRIMARY KEY,position text,is_super_admin bool,is_fired bool);
            CREATE TABLE restaurants(key text PRIMARY KEY,name text,force_status text);
            INSERT INTO users VALUES(99,'Owner',true,false),(98,'Other',false,false);
            INSERT INTO restaurants VALUES('fixture-Ю1','Synthetic Place','open'),('fixture-foreign','Other fixture','open');''')
        # Actual source migration DDL, not the simplified #956 test table.
        for n in ("002_create_sales_tables.sql","036_sales_iiko_pilot.sql","040_sales_iiko_unknown_metrics.sql"):
            sql(SOURCE,(ROOT/"database"/n).read_bytes())
        sql(SOURCE,'''INSERT INTO sales_imports(id,restaurant_key,filename,file_path,rows_count,status,processed_at)
            VALUES(1,'fixture-foreign','fixture.xlsx','/data/data/uploads/sales/20010102_010203_aabbccdd.xlsx',3,'completed','2001-01-02 00:01:00+03');
            INSERT INTO sales_records(id,import_id,restaurant_key,sale_date,total_amount,payment_method,extra_data)
            VALUES(1,1,'fixture-Ю1','2001-01-01',120.25,'cash','{"opening_hour":"12"}'),
            (2,1,'fixture-Ю1','2001-01-01',-20.15,'online','{"opening_hour":"13"}'),
            (3,1,'fixture-foreign','2001-01-01',999,'cash','{"opening_hour":"12"}');''')
        ids=sql(SOURCE,"SELECT current_database(),current_user,current_setting('server_version_num'),current_setting('data_directory'),current_setting('port'),current_setting('unix_socket_directories'),system_identifier FROM pg_control_system();").decode().strip().split("|")
        need(str(sock) in ids[5].split(","));ids[5]=str(sock)
        ident=dict(zip(("expected_db","expected_role","expected_version","expected_data_dir","expected_port","expected_socket","expected_system_id"),ids,strict=True))
        need(sql(SOURCE,source.preflight_query(ident)).strip()==b"ARCHIVE_SOURCE_SCHEMA_OK")
        need(sql(SOURCE,source.preflight_query(ident|{"expected_system_id":"0"})).strip()==b"ARCHIVE_SOURCE_IDENTITY_HOLD")
        sql(SOURCE,"ALTER TABLE sales_records ALTER COLUMN extra_data TYPE text USING extra_data::text")
        need(sql(SOURCE,source.preflight_query(ident)).strip()==b"ARCHIVE_SOURCE_SCHEMA_HOLD")
        sql(SOURCE,"ALTER TABLE sales_records ALTER COLUMN extra_data TYPE jsonb USING extra_data::jsonb")
        plan={"reference_approved":True,"approved_name":NAME,"approved_key":KEY,"approved_day":DAY,
              "expected_total":"100.10","expected_groups":2,"archive_at":"2001-01-03T00:00:00+03:00"}
        with make_zip(book())[0] as z:
            blob=z.fp.getvalue();manifest_sha=digest(z.read("MANIFEST.json"))
        now=datetime.now(timezone.utc);deadline=now+timedelta(minutes=20)
        src=dict(zip(("db","role","version","data_dir","port","socket","system_id"),ids,strict=True))
        src["source_identity_receipt_sha256"]="a"*64
        proof={"plan_sha256":digest(canonical(plan)),"zip_sha256":digest(blob),"source_manifest_sha256":manifest_sha,
               "expected_files":1,"prior_independent_catalog_verified":True}
        arm=prior.Arm({"source":src,"proof":proof},digest(b"synthetic independent owner arm"),99,deadline)
        calls=[]
        def execute(q):
            calls.append(q);return sql(SOURCE,q)
        def verify(a=arm,p=plan,data=blob):
            with zipfile.ZipFile(BytesIO(data)) as z:
                return source.prove_groups(a,legacy,z,p,ident,execute,source_class=SYNTHETIC)
        before=sql(SOURCE,"SELECT md5(string_agg(to_jsonb(r)::text,'|' ORDER BY id)) FROM sales_records r")
        value=verify()
        need(len(calls)==1 and value["amount"]=="100.10" and len(value["groups"])==2 and value["source_class"]==SYNTHETIC)
        need([r["amount"] for r in value["groups"]]==["120.25","-20.15"])
        need(sql(SOURCE,"SELECT md5(string_agg(to_jsonb(r)::text,'|' ORDER BY id)) FROM sales_records r")==before)
        # Exact same total and row count but group contents changed: HOLD.
        sql(SOURCE,"UPDATE sales_records SET total_amount=CASE WHEN id=1 THEN 121.25 ELSE -21.15 END WHERE id IN (1,2)")
        must_hold(verify)
        sql(SOURCE,"UPDATE sales_records SET total_amount=CASE WHEN id=1 THEN 120.25 ELSE -20.15 END WHERE id IN (1,2)")
        # Even old/tombstoned snapshot rows belong to strict iiko path, no fallback.
        sql(SOURCE,"INSERT INTO sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint) VALUES('fixture-Ю1','2001-01-01',NULL,'synthetic')")
        must_hold(verify)
        sql(SOURCE,"DELETE FROM sales_iiko_snapshots")
        must_hold(lambda:verify(prior.Arm(arm.manifest,arm.manifest_sha,98,deadline)))
        must_hold(lambda:verify(p=plan|{"approved_key":"fixture-foreign"}))
        print("EXACT_MIGRATION_SOURCE_CATALOG_AND_SAME_RR_WORKBOOK_GROUP_PROOF_OK",flush=True)
        # New separate target DB only; never grant a runtime role on the source.
        sql("postgres","CREATE DATABASE sales_archive_groups_fixture")
        sql("postgres","REVOKE ALL ON DATABASE postgres,template1,sales_history_source_secondary FROM PUBLIC")
        sql(TARGET,(ROOT/"deploy/sales_archive_private/projection.sql").read_bytes())
        oid=int(sql(TARGET,"SELECT oid FROM pg_database WHERE datname=current_database()").strip())
        meta=(sock/".s.PGSQL.5432").stat()
        with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="archive-groups-proof-") as work:
            work=Path(work);os.chown(work,0,11002);work.chmod(0o750)
            def write(name,obj):
                p=work/name;raw=canonical(obj);p.write_bytes(raw);os.chown(p,0,11002);p.chmod(0o440)
                return p,digest(raw)
            sealed,source_pin=write("proof.json",value)
            approval,approval_pin=write("approval.json",dict(format="SYNTHETIC_ARCHIVE_GROUP_PUBLICATION_V1",source_class=SYNTHETIC,
               source_sha256=source_pin,group_sha256=value["group_sha256"],revision=value["revision"],restaurant=KEY,day=DAY,
               amount=value["amount"],principal=99,target_database=TARGET,target_database_oid=oid,
               approved_at=now.isoformat(),expires_at=deadline.isoformat(),actual_approved=False,owner_authority_receipt_sha256="b"*64))
            binding=dict(format="PRIVATE_ARCHIVE_GROUP_BINDING_V1",source_sha256=source_pin,approval_sha256=approval_pin,
               source_class=SYNTHETIC,restaurant=KEY,day=DAY,amount=value["amount"],group_sha256=value["group_sha256"],
               revision=value["revision"],group_count=2,expires_at=deadline.isoformat(),database=TARGET,
               database_oid=oid,socket_dir=str(sock),port=5432,device=meta.st_dev,inode=meta.st_ino,owner_uid=meta.st_uid)
            bp,bpin=write("binding.json",binding)
            # Actual separate OS UIDs and PostgreSQL peer LOGIN. No password,
            # no access to the restored source, no role switch.
            # The hosted runner home is not traversable by synthetic UIDs.
            # Stage only the exact, minimal peer reader code in this fixture root.
            code_root=sock.parent/"reader-code"
            package=code_root/"deploy/sales_archive_private";package.mkdir(parents=True,mode=0o755)
            for filename in ("projection.py","common.py"):
                shutil.copyfile(ROOT/"deploy/sales_archive_private"/filename,package/filename)
                (package/filename).chmod(0o444)
            env={"PATH":"/usr/bin:/bin","PYTHONPATH":str(code_root),"PYTHONDONTWRITEBYTECODE":"1"}
            def child(uid,args,status=0):
                res=sp.run(["/usr/bin/setpriv","--reuid="+str(uid),"--regid=11002","--clear-groups",sys.executable,*map(str,args)],
                      cwd=code_root,env=env,stdout=sp.PIPE,stderr=sp.PIPE,timeout=20)
                if res.returncode!=status:
                    # Only synthetic diagnostics, no input values echoed.
                    print(res.stdout.decode(),res.stderr.decode(),flush=True)
                    raise RuntimeError("HOLD role action")
                return res.stdout.strip()
            prefix=["-m","deploy.sales_archive_private.projection"]
            need(child(10004,prefix+["--load-once",bp,bpin,sealed,approval])==b"ARCHIVE_GROUP_INSERTED_REVOKE_WRITER_REQUIRED")
            need(child(10004,prefix+["--load-once",bp,bpin,sealed,approval],78)==b"ARCHIVE_GROUP_HOLD")
            need(child(10002,prefix+["--verify-read-only",bp,bpin],78)==b"ARCHIVE_GROUP_HOLD")
            sql(TARGET,(ROOT/"deploy/sales_archive_private/revoke_writer.sql").read_bytes())
            code="""from deploy.sales_archive_private import projection as p
import sys,psycopg2
b=p.load(sys.argv[1],sys.argv[2]); r=p.read(b)
assert r['historical_only'] and not r['current'] and not r['iiko_certified']
assert r['checks'] is None and r['discounts'] is None and r['amount']=='100.10'
assert [x['amount'] for x in r['groups']]==['120.25','-20.15']
c=p.connect(b,p.READER);c.autocommit=True
with c.cursor() as q:
 q.execute('SET default_transaction_read_only=off')
 for s in ('SELECT * FROM archive_private.groups','SELECT * FROM archive_private.binding','UPDATE archive_private.groups SET amount=0','CREATE TEMP TABLE illegal(i int)','SET ROLE wokker_archive_group_writer'):
  try:q.execute(s)
  except psycopg2.errors.InsufficientPrivilege:pass
  else:raise AssertionError('unexpected grant')
c.close()
print('ARCHIVE_GROUP_PEER_READ_ONLY_HISTORICAL_ONLY_OK')"""
            need(child(10002,["-c",code,bp,bpin])==b"ARCHIVE_GROUP_PEER_READ_ONLY_HISTORICAL_ONLY_OK")
            sql(TARGET,"UPDATE archive_private.groups SET amount=amount+1 WHERE hour=12")
            need(child(10002,prefix+["--verify-read-only",bp,bpin],78)==b"ARCHIVE_GROUP_HOLD")
            sql(TARGET,"UPDATE archive_private.groups SET amount=amount-1 WHERE hour=12")
            need(child(10002,prefix+["--verify-read-only",bp,bpin])==b"ARCHIVE_GROUP_READER_OK_HISTORICAL_ONLY")
        print("ARCHIVE_GROUP_SOURCE_REVIEW_WRITER_REVOKE_PEER_READ_AND_TAMPER_HOLD_OK",flush=True)
    finally:
        cmd("rm","-f","-v",cid)
        need(not cmd("ps","-aq","--filter","name=^/"+name+"$").strip())


if __name__=="__main__":main()
