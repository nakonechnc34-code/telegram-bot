"""Synthetic-only native auth ACL proof; never connect to restored/production DB."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess as sp
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PG = "/var/run/postgresql"
DB = "native_auth_fixture"
ADMIN = "fixture_admin"
AUTH = "fixture_central"
MOD = "fixture_module"
OWNER = 99
HOST = "wokkeruser.ru"


def need(ok):
    if not ok:
        raise RuntimeError("HOLD fixture contract")


def key(n):
    v = (Path("/keys") / n).read_text().strip()
    need(len(v) == 64 and all(c in "0123456789abcdef" for c in v))
    return v


def fixture():
    # Fixed local-only path; reject environment/database overrides and non-fixture invocation.
    need(os.environ.get("WOKKER_NATIVE_AUTH_FIXTURE") == "1"
         and not any(os.environ.get(n) for n in ("DATABASE_URL", "ADMIN_PASSWORD",
             "WOKKER_PORTAL_SESSION_SECRET", "WOKKER_EMPLOYEE_AUTH_DATABASE_URL")))
    import psycopg2
    from psycopg2.extensions import make_dsn
    import aiohttp
    from aiohttp import web
    from contextlib import closing

    def conn(role=ADMIN, db=DB):
        return psycopg2.connect(host=PG, dbname=db, user=role,
            password=key({ADMIN:"admin",AUTH:"auth",MOD:"module"}[role]), connect_timeout=3)

    os.environ.update(DATABASE_URL=make_dsn(host=PG, dbname=DB, user=AUTH,
        password=key("auth")), ADMIN_PASSWORD=key("admin"),
        WOKKER_PORTAL_SESSION_SECRET=key("session"),
        LOGIN_RATE_LIMIT_PER_MINUTE="100", PYTHON_DOTENV_DISABLED="1")
    from utils.security import hash_password
    from utils import employee_auth_pool
    from routes import portal_session as central
    from utils.auth_helpers import _sync_get_user

    # Synthetic existing registry: create one fixture credential per account only
    # at initial seed. The new auth projection NEVER stores/copies a verifier.
    with closing(conn(ADMIN,"postgres")) as c:
        c.autocommit = True
        with c.cursor() as q:
            q.execute("SELECT current_user,current_database(),current_setting('server_version_num'),inet_server_addr()")
            need(q.fetchone() == (ADMIN,"postgres","170012",None))
            q.execute("CREATE ROLE registry_view_owner NOLOGIN NOINHERIT")
            q.execute("CREATE ROLE fixture_central LOGIN NOINHERIT PASSWORD %s",(key("auth"),))
            q.execute("CREATE ROLE fixture_module LOGIN NOINHERIT PASSWORD %s",(key("module"),))
            q.execute("CREATE DATABASE native_auth_fixture")
            q.execute("CREATE DATABASE native_module_fixture")
            q.execute("REVOKE ALL ON DATABASE postgres,template1,native_auth_fixture,native_module_fixture FROM PUBLIC")
            q.execute("GRANT CONNECT ON DATABASE native_auth_fixture TO fixture_central")
            q.execute("GRANT CONNECT ON DATABASE native_module_fixture TO fixture_module")
            q.execute("ALTER ROLE fixture_central IN DATABASE native_auth_fixture SET search_path TO central_pilot,pg_catalog")
    with closing(conn()) as c, c:
        with c.cursor() as q:
            q.execute("""
            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            CREATE TABLE public.users(user_id bigint PRIMARY KEY, login text UNIQUE NOT NULL,
                position text, is_super_admin bool NOT NULL, is_admin bool NOT NULL,
                is_fired bool NOT NULL, is_blocked bool NOT NULL, permissions jsonb,
                restaurant_key text, additional_restaurant_keys text[], office_employee bool,
                password_hash text, unrelated_private_fixture text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            INSERT INTO public.web_sessions VALUES ('synthetic-old-session-never-copied',99,now());
            CREATE TABLE public.module_private(id int);
            CREATE TABLE public.wokker_employee_password_campaign_members(user_id bigint,completed_at timestamptz);
            INSERT INTO public.wokker_employee_password_campaign_members VALUES(99,NULL),(98,NULL);
            """)
            for uid,login,pos,owner,fired,blocked in [
                (99,"own99","Owner",True,False,False),(98,"oth98","Owner",True,False,False),
                (97,"emp97","Employee",False,False,False),(96,"fir96","Owner",True,True,False),
                (95,"blk95","Owner",True,False,True),(94,"gst94","тайный гость",True,False,False)]:
                q.execute("""INSERT INTO public.users VALUES(%s,%s,%s,%s,true,%s,%s,'{}',
                    'own',ARRAY['own'],false,%s,'unused-fixture')""",
                    (uid,login,pos,owner,fired,blocked,hash_password(key("login"))))
            # Explicit base RLS/ACL even for NOLOGIN view owner. Its only UPDATE
            # grant is user_id for FOR UPDATE row locking; it cannot change the
            # verifier/role. No role memberships, no SET ROLE by runtime.
            q.execute("""
            ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
            ALTER TABLE public.users FORCE ROW LEVEL SECURITY;
            GRANT USAGE ON SCHEMA public TO registry_view_owner;
            GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,
                permissions,restaurant_key,additional_restaurant_keys,office_employee,password_hash),
                UPDATE(user_id) ON public.users TO registry_view_owner;
            CREATE POLICY owner_read ON public.users FOR SELECT TO registry_view_owner USING(user_id=99);
            CREATE POLICY owner_lock ON public.users FOR UPDATE TO registry_view_owner
                USING(user_id=99) WITH CHECK(user_id=99);
            CREATE SCHEMA central_pilot AUTHORIZATION registry_view_owner;
            SET ROLE registry_view_owner;
            CREATE VIEW central_pilot.users WITH (security_barrier=true) AS
                SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,permissions,
                       restaurant_key,additional_restaurant_keys,office_employee,password_hash,
                       false AS lock_sentinel
                FROM public.users WHERE user_id=99 AND is_super_admin IS TRUE
                    AND is_fired IS FALSE AND is_blocked IS FALSE
                    AND position IS NOT NULL AND lower(btrim(position))<>'тайный гость';
            CREATE TABLE central_pilot.web_sessions(
                token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
                user_id bigint NOT NULL CHECK(user_id=99), last_used_at timestamptz NOT NULL);
            GRANT USAGE ON SCHEMA central_pilot TO fixture_central;
            GRANT SELECT ON central_pilot.users,central_pilot.web_sessions TO fixture_central;
            GRANT UPDATE(lock_sentinel) ON central_pilot.users TO fixture_central;
            GRANT INSERT(token,user_id,last_used_at),UPDATE(last_used_at),DELETE
                ON central_pilot.web_sessions TO fixture_central;
            RESET ROLE;
            """)
    def admin(statement, params=()):
        with closing(conn()) as c,c:
            with c.cursor() as q:
                q.execute(statement,params)
                return q.fetchone() if q.description else None
    def denied(c,statement,states=("42501",)):
        try:
            with c,c.cursor() as q:
                q.execute(statement)
        except psycopg2.Error as e:
            need(e.pgcode in states)
        else:
            raise RuntimeError("HOLD unexpected ACL")
    # Actual role login, deliberately override read-only default: ACL must hold.
    with closing(conn(AUTH)) as c:
        with c,c.cursor() as q:
            q.execute("SET TRANSACTION READ WRITE")
            q.execute("SELECT current_user,current_database(),inet_server_addr() IS NULL,count(*) FROM users GROUP BY 1,2,3")
            need(q.fetchone()==(AUTH,DB,True,1))
            q.execute("SELECT user_id FROM users WHERE user_id=99 FOR UPDATE")
            need(q.fetchone()==(99,))
            q.execute("""SELECT NOT has_schema_privilege('public','USAGE')
                AND NOT has_schema_privilege('central_pilot','CREATE')
                AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
                AND NOT EXISTS(SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=current_user)
                AND NOT EXISTS(SELECT FROM pg_roles WHERE rolname=current_user AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls))""")
            need(q.fetchone()==(True,))
        for stmt in ("SELECT * FROM public.users","SELECT * FROM public.web_sessions",
                     "SELECT * FROM public.module_private","SELECT * FROM public.wokker_employee_password_campaign_members",
                     "UPDATE users SET password_hash='invalid'","UPDATE users SET is_super_admin=false",
                     "UPDATE users SET user_id=98","DELETE FROM users","SET ROLE registry_view_owner",
                     "CREATE TEMP TABLE forbidden(n int)",
                     "UPDATE web_sessions SET user_id=98","UPDATE web_sessions SET token='invalid'"):
            denied(c,stmt)
        denied(c,"UPDATE users SET lock_sentinel=true",("0A000","55000"))
        denied(c,"INSERT INTO web_sessions VALUES ('legacy-token',99,now())",("23514",))
        denied(c,"INSERT INTO web_sessions VALUES (repeat('a',64),98,now())",("23514",))
    for role,db in ((AUTH,"native_module_fixture"),(MOD,DB),(AUTH,"postgres")):
        try:
            with closing(conn(role,db)):
                raise RuntimeError("HOLD cross database access")
        except psycopg2.OperationalError:
            pass
    with closing(conn(MOD,"native_module_fixture")) as c:
        denied(c,"SELECT * FROM central_pilot.users",("42501","42P01"))
    need(admin("SELECT count(*) FROM central_pilot.web_sessions")== (0,))
    need(admin("SELECT count(*) FROM public.web_sessions")== (1,))
    print("RESTORED_REGISTRY_DIRECT_VIEW_ACL_OK",flush=True)

    async def actual_http():
        # No network/TLS test here: real native handlers through one local Unix
        # HTTP socket. Existing #963/#969 separately prove private TLS.
        app=web.Application()
        central.register_portal_session_routes(app)
        paths={r.resource.canonical for r in app.router.routes()}
        need(paths=={"/api/portal/mobile/login","/api/portal/login","/api/portal/session","/api/portal/logout"})
        runner=web.AppRunner(app,access_log=None)
        await runner.setup()
        sock="/tmp/native-fixture.sock"
        await web.UnixSite(runner,sock).start()
        hdr={"Host":HOST,"Origin":"https://"+HOST}
        base="http://"+HOST
        try:
            async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=sock),
                    cookie_jar=aiohttp.DummyCookieJar()) as client:
                async def login(name,pwd):
                    async with client.post(base+"/api/portal/login",headers=hdr,
                        json={"login":name,"password":pwd}) as r:
                        return r.status,r.cookies.get(central.PORTAL_COOKIE_NAME)
                async def session(cookie):
                    async with client.get(base+"/api/portal/session",
                        headers={"Host":HOST,"Cookie":central.PORTAL_COOKIE_NAME+"="+cookie}) as r:
                        return r.status
                # Native rate limiter allows five attempts per Unix peer; a
                # valid login resets it. Do not patch/reset it in fixture.
                os.environ["WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN"]="0"
                for other in ("oth98","emp97","fir96"):
                    need((await login(other,key("login")))[0]==401)
                need((await login("own99","wrong-fixture"))[0]==401)
                status,first_cookie=await login("own99",key("login"))
                need(status==200 and first_cookie)
                async with client.post(base+"/api/portal/logout",headers={**hdr,
                    "Cookie":central.PORTAL_COOKIE_NAME+"="+first_cookie.value}) as r:
                    need(r.status==200)
                for other in ("blk95","gst94"):
                    need((await login(other,key("login")))[0]==401)
                status,cookie=await login("own99",key("login"))
                need(status==200 and cookie and cookie["secure"] and cookie["httponly"])
                cookie=cookie.value
                need(await session(cookie)==200)
                need(await session("synthetic-old-session-never-copied")==401)
                need(admin("SELECT count(*) FROM central_pilot.web_sessions")==(1,))
                for column in ("is_blocked","is_fired","is_super_admin"):
                    value=column!="is_super_admin"
                    # Change only the synthetic existing registry. Direct view
                    # sees current state without any copied or updated verifier.
                    admin("UPDATE public.users SET "+column+"=%s WHERE user_id=99",(value,))
                    need(await session(cookie)==401)
                    need((await login("own99",key("login")))[0]==401)
                    admin("UPDATE public.users SET "+column+"=%s WHERE user_id=99",(not value,))
                async with client.post(base+"/api/portal/logout",headers={**hdr,
                    "Cookie":central.PORTAL_COOKIE_NAME+"="+cookie}) as r:
                    need(r.status==200)
                need(await session(cookie)==401)
                need(admin("SELECT count(*) FROM central_pilot.web_sessions")==(0,))
                # Campaign is explicitly ON only in this synthetic phase. Native
                # dedicated pool missing -> no issuance, never fallback to legacy.
                os.environ["WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN"]="1"
                need(employee_auth_pool.campaign_requested())
                status,_=await login("own99",key("login"))
                need(status>=400)
                need(admin("SELECT count(*) FROM central_pilot.web_sessions")==(0,))
                need(admin("SELECT count(*) FROM public.web_sessions")==(1,))
                print("NATIVE_OWNER_LOGIN_REVOKE_AND_CAMPAIGN_FAIL_CLOSED_OK",flush=True)
        finally:
            await runner.cleanup()
    asyncio.run(actual_http())


def orchestrate():
    need(os.getenv("GITHUB_ACTIONS")=="true" and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted"
         and not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"))
    spec=importlib.util.spec_from_file_location("locked",REPO/"tests/central_entry_source26/entry.py")
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
    prefix="wokker-native-auth-fixture-"+secrets.token_hex(8)
    made=[]; volumes=[]
    with tempfile.TemporaryDirectory(prefix=prefix) as work:
        work=Path(work);cfg=work/"docker";cfg.mkdir()
        docker=["docker","--config",str(cfg),"--host=unix:///var/run/docker.sock"]
        env=p.ENV.copy()
        def cmd(*a):
            return sp.check_output(docker+list(a),env=env,timeout=180)
        keys=work/"keys";keys.mkdir()
        for n in ("admin","auth","module","session","login"):
            f=keys/n;f.write_text(secrets.token_hex(32));f.chmod(0o444)
        ctx=work/"ctx";ctx.mkdir();(ctx/"wheels").mkdir();(ctx/"app").mkdir()
        (ctx/"locked-requirements.txt").write_text(p.wheelset(ctx/"wheels",True))
        paths=["config.py","db.py","routes","utils","middleware","scripts","tests/native_registry_auth_off"]
        archive=sp.check_output(["git","-C",str(REPO),"archive","HEAD",*paths],env=env)
        sp.run(["tar","-xf","-","-C",ctx/"app"],input=archive,check=True)
        shutil.copyfile(REPO/"tests/central_history_off/Dockerfile",ctx/"Dockerfile")
        for role,(ref,ident) in p.BASES.items():
            cmd("pull","--platform=linux/amd64",ref)
            need(json.loads(cmd("image","inspect",ref))[0]["Id"]==ident)
        image=prefix+":run"
        cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",image,str(ctx))
        try:
            vol=prefix+"-socket";cmd("volume","create",vol);volumes.append(vol)
            db=cmd("run","-d","--name",prefix+"-db","--pull=never","--network=none",
                "--tmpfs=/var/lib/postgresql/data:rw,nosuid,nodev,size=512m",
                "-v",vol+":/var/run/postgresql","-v",str(keys/"admin")+":/keys/admin:ro",
                "-e","POSTGRES_USER=fixture_admin","-e","POSTGRES_DB=postgres",
                "-e","POSTGRES_PASSWORD_FILE=/keys/admin",
                "-e","POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=reject --data-checksums",
                p.BASES["postgres"][0],"postgres","-c","listen_addresses=","-c","log_statement=none",
                "-c","log_min_error_statement=panic").decode().strip();made.append(db)
            for _ in range(60):
                if sp.run(docker+["exec",db,"sh","-ec",
                    "test $(head -1 /var/lib/postgresql/data/postmaster.pid) = 1 && pg_isready -q"],
                    env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0:break
                time.sleep(1)
            else:raise RuntimeError("HOLD PG ready")
            app=cmd("create","--name",prefix+"-app","--pull=never","--network=none",
                "--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",
                "--user=10003:11002","--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
                "-v",vol+":/var/run/postgresql:ro","-v",str(keys)+":/keys:ro",
                "-e","WOKKER_NATIVE_AUTH_FIXTURE=1","--entrypoint","python",image,
                "/lab/tests/native_registry_auth_off/run.py","--fixture").decode().strip();made.append(app)
            for ident in made:
                h=json.loads(cmd("inspect",ident))[0]["HostConfig"]
                need(h["NetworkMode"]=="none" and not h["PortBindings"] and not h["Privileged"])
            print(cmd("start","-a",app).decode(),end="")
            need(json.loads(cmd("inspect",app))[0]["State"]["ExitCode"]==0)
            print("NATIVE_RESTORED_AUTH_FIXTURE_CLEAN_OK",flush=True)
        finally:
            for ident in reversed(made):
                sp.run(docker+["rm","-f","-v",ident],env=env,check=False,stdout=sp.DEVNULL)
            for v in volumes:
                sp.run(docker+["volume","rm",v],env=env,check=False,stdout=sp.DEVNULL)
            sp.run(docker+["image","rm",image],env=env,check=False,stdout=sp.DEVNULL)


if __name__=="__main__":
    if sys.argv[1:]==["--synthetic-ci"]:orchestrate()
    elif sys.argv[1:]==["--fixture"]:fixture()
    else:raise SystemExit("OFF")
