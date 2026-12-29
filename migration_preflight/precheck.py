"""Non-exporting source maintenance precheck. No application import or workers."""
import hashlib
import http.client
import http.server
import importlib.util
import json
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import sys
import time
import threading
from dataclasses import dataclass

MODE = "WOKKER_MIGRATION_SOURCE_PRECHECK"
HERE = Path(__file__).resolve().parent
CA_FILE = HERE / "supabase-prod-ca-2021.crt"
CA_HASH = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"
PUBLIC_STORAGE = "storage.yandexcloud.net"
APP_SCHEMAS = ("public", "wokker_push_policy", "wokker_push_runtime",
    "wokker_stoplists_plan", "wokker_vendor_reviews", "wokker_yandex_acl",
    "wokker_yandex_collector", "wokker_yandex_health", "wokker_yandex_ratings")
MANAGED_SCHEMAS = ("auth","extensions","graphql","graphql_public","pgbouncer",
    "realtime","storage","supabase_migrations","vault")
DATABASE_OWNER_SCHEMAS = {"public","wokker_push_policy","wokker_push_runtime",
    "extensions","supabase_migrations"}
EXPECTED_OWNERS = {name: ("database_owner" if name in DATABASE_OWNER_SCHEMAS
    else "wokker_role" if name in APP_SCHEMAS else "managed_role")
    for name in APP_SCHEMAS+MANAGED_SCHEMAS}
HOST_ENV = "WOKKER_IIKO_SHARED_ADMISSION_POOLER_HOST"
PROJECT_ENV = "WOKKER_IIKO_SHARED_ADMISSION_POOLER_PROJECT_REF"
DB_ENV = "WOKKER_IIKO_SHARED_ADMISSION_DB"
OVERRIDES = frozenset(("PGHOST","PGHOSTADDR","PGPORT","PGDATABASE","PGUSER","PGPASSWORD",
    "PGPASSFILE","PGSERVICE","PGSERVICEFILE","PGOPTIONS","PGAPPNAME","PGSSLMODE",
    "PGSSLROOTCERT","PGSSLCERT","PGSSLKEY","PGSSLCRL","PGSSLCRLDIR","PGSSLSNI",
    "PGSSLPASSWORD","PGSSLNEGOTIATION","PGSSLMINPROTOCOLVERSION","PGSSLMAXPROTOCOLVERSION",
    "PGGSSENCMODE","PGGSSLIB","PGKRBSRVNAME","PGREQUIRESSL","PGCONNECT_TIMEOUT",
    "PGTARGETSESSIONATTRS","PGLOADBALANCEHOSTS","PGREQUIREAUTH"))


@dataclass(frozen=True, repr=False)
class Target:
    host: str
    port: int
    database: str
    user: str
    password: str
    ca: str
    role: str


def pinned_ca(path=CA_FILE, digest=CA_HASH):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022 or not 1 <= info.st_size <= 65536:
            raise ValueError()
        body = os.read(fd, 65537)
        if hashlib.sha256(body).hexdigest() != digest:
            raise ValueError()
    finally:
        os.close(fd)
    return str(path)


def source_target(env):
    from psycopg2.extensions import parse_dsn
    if any(env.get(k) for k in OVERRIDES):
        raise ValueError()
    host, project, db = (env.get(k, "") for k in (HOST_ENV, PROJECT_ENV, DB_ENV))
    raw = env.get("DATABASE_URL", "")
    if not 1 <= len(raw) <= 8192:
        raise ValueError()
    cfg = parse_dsn(raw)
    if (set(cfg) - {"host","port","dbname","user","password","sslmode","sslrootcert"}
            or not re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com", host)
            or not re.fullmatch(r"[a-z0-9]{20}", project)
            or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}", db)
            or cfg.get("host") != host or cfg.get("dbname") != db
            or cfg.get("user") != "postgres." + project
            or cfg.get("port","5432") != "5432" or not cfg.get("password")
            or len(cfg["password"]) > 4096
            or cfg.get("sslmode","prefer") not in ("prefer","require","verify-ca","verify-full")
            or cfg.get("sslrootcert","/app/certs/supabase-prod-ca-2021.crt") != "/app/certs/supabase-prod-ca-2021.crt"):
        raise ValueError()
    return Target(host, 5432, db, cfg["user"], cfg["password"], pinned_ca(), "postgres")


DEPENDENCIES = r"""
WITH app AS (SELECT oid FROM pg_namespace WHERE nspname=ANY(%s)),
obj AS (
 SELECT 'pg_class'::regclass::oid classid,c.oid FROM pg_class c WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_proc'::regclass::oid,p.oid FROM pg_proc p WHERE p.pronamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_type'::regclass::oid,t.oid FROM pg_type t WHERE t.typnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_constraint'::regclass::oid,c.oid FROM pg_constraint c WHERE c.connamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_trigger'::regclass::oid,t.oid FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_attrdef'::regclass::oid,d.oid FROM pg_attrdef d JOIN pg_class c ON c.oid=d.adrelid WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_policy'::regclass::oid,p.oid FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_rewrite'::regclass::oid,r.oid FROM pg_rewrite r JOIN pg_class c ON c.oid=r.ev_class WHERE c.relnamespace IN(SELECT oid FROM app)
)
SELECT
 (SELECT count(*) FROM obj o JOIN pg_depend d ON d.classid=o.classid AND d.objid=o.oid
   CROSS JOIN LATERAL pg_identify_object(d.refclassid,d.refobjid,d.refobjsubid) i
   WHERE i.schema IS NOT NULL AND left(i.schema,3)<>'pg_' AND i.schema<>'information_schema'
      AND i.schema NOT IN(SELECT nspname FROM pg_namespace WHERE oid IN(SELECT oid FROM app))) +
 (SELECT count(*) FROM pg_proc p WHERE p.pronamespace IN(SELECT oid FROM app)
   AND p.prosrc ~* '(^|[^a-z_])"?(auth|storage|vault|realtime|graphql|graphql_public|cron|supabase_migrations)"?[[:space:]]*\.') +
 (SELECT count(*) FROM pg_constraint c JOIN pg_class x ON x.oid=c.conrelid JOIN pg_class y ON y.oid=c.confrelid
   WHERE c.contype='f' AND ((x.relnamespace IN(SELECT oid FROM app))<>(y.relnamespace IN(SELECT oid FROM app)))) +
 (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid
   WHERE NOT t.tgisinternal AND ((c.relnamespace IN(SELECT oid FROM app))<>(p.pronamespace IN(SELECT oid FROM app))));
"""


def read_catalog(target):
    import psycopg2
    conn = psycopg2.connect(host=target.host, port=target.port, dbname=target.database,
        user=target.user, password=target.password, sslmode="verify-full",
        sslrootcert=target.ca, ssl_min_protocol_version="TLSv1.2",
        gssencmode="disable", connect_timeout=3)
    try:
        if conn.info.ssl_in_use is not True:
            raise ValueError()
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur.execute("SET LOCAL statement_timeout=2500")
            cur.execute("SET LOCAL lock_timeout=1000")
            cur.execute("SET LOCAL search_path=pg_catalog")
            cur.execute("""SELECT current_database(),current_user,session_user,
                current_setting('server_version_num')::int,
                current_setting('transaction_read_only')='on',
                (SELECT ssl FROM pg_catalog.pg_stat_ssl WHERE pid=pg_backend_pid())""")
            db,user,session,version,readonly,backend_tls = cur.fetchone()
            if (db,user,session)!=(target.database,target.role,target.role) or version//10000!=17 or readonly is not True or backend_tls is not True:
                raise ValueError()
            cur.execute("""SELECT n.nspname,
                CASE WHEN left(r.rolname,7)='wokker_' THEN 'wokker_role'
                WHEN r.rolname IN ('postgres','pg_database_owner') THEN 'database_owner'
                WHEN left(r.rolname,9)='supabase_' OR r.rolname IN
                    ('authenticator','pgbouncer','anon','authenticated','service_role')
                    THEN 'managed_role' ELSE 'other_role' END
                FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
                WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'""")
            owners=dict(cur.fetchall())
            found=sum(name in owners for name in APP_SCHEMAS)
            managed=sum(name in owners for name in MANAGED_SCHEMAS)
            unexpected=len(set(owners)-set(EXPECTED_OWNERS))
            owner_mismatch=sum(owners.get(name)!=category for name,category in EXPECTED_OWNERS.items())
            unknown_wokker=sum(name.startswith("wokker_") and name not in APP_SCHEMAS for name in owners)
            cur.execute("""SELECT count(*) FILTER(WHERE relkind IN('r','p')),
                count(*) FILTER(WHERE relkind='S') FROM pg_class c JOIN pg_namespace n
                ON n.oid=c.relnamespace WHERE n.nspname=ANY(%s)""",(list(APP_SCHEMAS),))
            tables,sequences = cur.fetchone()
            cur.execute("""SELECT count(*) FROM pg_proc p JOIN pg_namespace n
                ON n.oid=p.pronamespace WHERE n.nspname=ANY(%s)""",(list(APP_SCHEMAS),))
            routines, = cur.fetchone()
            cur.execute(DEPENDENCIES,(list(APP_SCHEMAS),))
            dependencies, = cur.fetchone()
            cur.execute("""SELECT pg_database_size(current_database()),
                (SELECT count(*) FROM pg_foreign_server),
                (SELECT count(*) FROM pg_largeobject_metadata)""")
            size,foreign,large_objects = cur.fetchone()
            return dict(version=version,backend_tls=True,read_only=True,
                database_bytes=size,schemas=found,managed_schemas=managed,
                unknown_non_system_schemas=unexpected,unknown_wokker_schemas=unknown_wokker,
                namespace_owner_mismatches=owner_mismatch,
                tables=tables,sequences=sequences,routines=routines,
                managed_dependencies=dependencies,foreign_servers=foreign,
                large_objects=large_objects,scope_qualified=found==len(APP_SCHEMAS)
                and managed==len(MANAGED_SCHEMAS)
                and unexpected==owner_mismatch==dependencies==foreign==large_objects==0)
    finally:
        conn.rollback()
        conn.close()


def storage_head(host=PUBLIC_STORAGE, port=443, context=None):
    # The production caller supplies no arguments. Test injection is not exposed
    # through command line/env; no URL, redirects, authorization or body reads.
    context = context or ssl.create_default_context(cafile="/etc/ssl/certs/ca-certificates.crt")
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
        raise ValueError()
    conn=http.client.HTTPSConnection(host,port,context=context,timeout=4)
    try:
        conn.request("HEAD","/",headers={"Connection":"close","User-Agent":"Wokker-Migration-Precheck/1"})
        response=conn.getresponse()
        return response.status==200
    finally:
        conn.close()


def tool_ready():
    clean={"PATH":"/usr/bin:/bin:/usr/local/bin","LANG":"C","LC_ALL":"C"}
    def version(command, pattern):
        r=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            timeout=3,check=True,env=clean)
        return bool(re.match(pattern,r.stdout.decode("ascii","strict")))
    return {"pg_dump17":version(["/usr/lib/postgresql/17/bin/pg_dump","--version"],r"pg_dump \(PostgreSQL\) 17\."),
            "age":version(["/usr/bin/age","--version"],r"v?[0-9]+\.[0-9]+\.[0-9]+")}


def scan_data():
    spec=importlib.util.spec_from_file_location("reviewed_inventory",HERE/"migration_data_inventory.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    result=mod.inspect_inventory()
    # statvfs is fixed path metadata, no file content. Only qualified mount.
    if result["mount_verified"]:
        space=os.statvfs("/data")
        result["filesystem_available_bytes"]=space.f_bavail*space.f_frsize
    return result


def precheck():
    result={"phase":"HOLD","export_supported":False}
    for name,check in (("tools",tool_ready),("inventory",scan_data),
                       ("storage_https",storage_head),
                       ("database",lambda:read_catalog(source_target(os.environ)))):
        try:
            result[name]=check()
        except Exception:
            result[name]="unverified"
    return result


class _HealthHandler(http.server.BaseHTTPRequestHandler):
    server_version="WokkerMaintenance"
    sys_version=""
    def log_message(self,*_):
        pass
    def _respond(self,head=False):
        healthy=self.path=="/api/health"
        body=(b'{"status":"maintenance","application":false}' if healthy
              else b'{"status":"maintenance","available":false}')
        self.send_response(200 if healthy else 503)
        self.send_header("Content-Type","application/json")
        self.send_header("Cache-Control","no-store")
        self.send_header("Connection","close")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        if not head:
            self.wfile.write(body)
    def do_GET(self):
        self._respond()
    def do_HEAD(self):
        self._respond(head=True)


class _HealthServer(http.server.HTTPServer):
    # Fixed port/path, one bounded socket at a time; no request log or data.
    def get_request(self):
        sock,address=super().get_request()
        sock.settimeout(2)
        return sock,address


def health_start():
    server=_HealthServer(("0.0.0.0",8080),_HealthHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server


def main(args):
    # No supported export path, no marker writes, no app imports.
    if os.getenv(MODE)!="1" or args not in (["--precheck-only"],["--internal-precheck"]):
        print('{"phase":"DISABLED","export_supported":false}',flush=True)
        return 0
    if args==["--internal-precheck"]:
        print(json.dumps(precheck(),separators=(",",":")),flush=True)
        return 0
    try:
        health_start()
    except Exception:
        print('{"phase":"HOLD","status":"health_unavailable","export_supported":false}',flush=True)
        return 2
    try:
        # Keep a process-level deadline even if DNS or filesystem syscall hangs.
        r=subprocess.run([sys.executable,"-I",str(Path(__file__).resolve()),"--internal-precheck"],
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=25,check=True)
        output=json.loads(r.stdout)
        if not isinstance(output,dict) or output.get("phase")!="HOLD" or output.get("export_supported") is not False:
            raise ValueError()
        print(json.dumps(output,separators=(",",":")),flush=True)
    except Exception:
        print('{"phase":"HOLD","status":"unverified","export_supported":false}',flush=True)
    # A successful or failed precheck is terminal. Remain inert pending owner
    # intervention rather than exit and provoke an auto-restart. No export flag
    # or durable marker write exists in this version.
    while True:
        time.sleep(3600)


if __name__=="__main__":
    sys.exit(main(sys.argv[1:]))
