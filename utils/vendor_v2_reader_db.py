"""OFF-gated dedicated SELECT-only connection for the future V2 owner view.

No source/Telegram, startup DDL, worker, V1 fallback or provider switch.
Uses the existing strict verify-full Supabase parser and same-DB witness.
"""
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
import re
import stat
from threading import BoundedSemaphore

import psycopg2
from psycopg2.extras import RealDictCursor
from db import get_conn as primary_conn
from utils import iiko_review_connection as witness

FLAG="WOKKER_VENDOR_V2_EXCEPTION_ADMIN"
DB_FLAG="WOKKER_VENDOR_V2_EXCEPTION_DB_ENABLED"
ROLE="wokker_vendor_v2_reader"
URL_KEY="WOKKER_VENDOR_V2_READER_DATABASE_URL"
MODE_KEY="WOKKER_VENDOR_V2_READER_DB_MODE"
CA_KEY="WOKKER_VENDOR_V2_READER_DB_CA_FILE"
ROLE_KEY="WOKKER_VENDOR_V2_READER_DB_ROLE"
SEAL_FILE="WOKKER_VENDOR_V2_EXCEPTION_SEAL_FILE"
SEAL_KEY="WOKKER_VENDOR_V2_EXCEPTION_SEAL_KEY"
SELECTOR_KEY="WOKKER_VENDOR_V2_EXCEPTION_SELECTOR_KEY"
TABLES=("control","route","storage_receipt","observation","presence","claim","delivery_result",
        "source_authority","source_route","full_source_receipt","source_witness","source_presence")
MAX_SEAL=32*1024*1024
_slots=BoundedSemaphore(2)


class Unavailable(psycopg2.OperationalError):
    def __init__(self):super().__init__("Vendor V2 read-only connection unavailable")


def enabled(environ=None):
    e=os.environ if environ is None else environ
    return e.get(FLAG)=="1"


def configuration(environ=None):
    e=os.environ if environ is None else environ
    if not enabled(e) or e.get(DB_FLAG)!="1" or e.get(ROLE_KEY)!=ROLE:raise Unavailable
    try:
        c=witness.configuration({witness.URL_KEY:e.get(URL_KEY),witness.MODE_KEY:e.get(MODE_KEY),
            witness.CA_KEY:e.get(CA_KEY),witness.ROLE_KEY:e.get(ROLE_KEY)})
    except witness.DedicatedUnavailable:raise Unavailable from None
    if c is None:raise Unavailable
    return c


def _pairs(items):
    result={}
    for k,v in items:
        if k in result:raise ValueError
        result[k]=v
    return result


def seal_config(environ=None):
    """Protected immutable seal file; never raw legacy records in HTTP/logs."""
    e=os.environ if environ is None else environ
    if not enabled(e) or e.get(DB_FLAG)!="1":raise Unavailable
    path=e.get(SEAL_FILE);a=e.get(SEAL_KEY);b=e.get(SELECTOR_KEY)
    if (type(path) is not str or not path.startswith("/") or len(path)>512 or "\x00" in path
            or type(a) is not str or re.fullmatch(r"[0-9a-f]{64}",a) is None
            or type(b) is not str or re.fullmatch(r"[0-9a-f]{64}",b) is None or a==b):raise Unavailable
    fd=None
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        before=os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid not in (0,os.geteuid())
                or stat.S_IMODE(before.st_mode) not in (0o400,0o600) or not 1<=before.st_size<=MAX_SEAL):raise ValueError
        with os.fdopen(fd,"rb") as f:
            fd=None;raw=f.read(MAX_SEAL+1);after=os.fstat(f.fileno())
        if len(raw)!=before.st_size or (before.st_dev,before.st_ino,before.st_mtime_ns,before.st_size)!=(after.st_dev,after.st_ino,after.st_mtime_ns,after.st_size):raise ValueError
        x=json.loads(raw,object_pairs_hook=_pairs)
        if type(x) is not dict or set(x)!={"seal","signature"} or type(x["seal"]) is not dict or type(x["signature"]) is not str:raise ValueError
        return x["seal"],x["signature"],bytes.fromhex(a),bytes.fromhex(b),hashlib.sha256(raw).digest()
    except (OSError,ValueError,TypeError,UnicodeError,RecursionError):raise Unavailable from None
    finally:
        if fd is not None:os.close(fd)


_ATTEST="""WITH r AS (SELECT p.*,d.oid AS database_oid,d.datdba FROM pg_roles p JOIN pg_database d ON d.datname=current_database() WHERE p.rolname=current_user),
 expected(name) AS (SELECT unnest(%s::text[])), schema_owner AS (
 SELECT n.oid,n.nspowner,o.rolname FROM pg_namespace n JOIN pg_roles o ON o.oid=n.nspowner
 WHERE n.nspname='wokker_vendor_v2' AND o.rolname='wokker_vendor_v2_storage' AND NOT o.rolcanlogin AND NOT o.rolsuper
 AND NOT o.rolbypassrls AND NOT o.rolcreaterole AND NOT o.rolcreatedb AND NOT o.rolreplication
)
SELECT r.rolname AS role,current_database() AS database,
 (current_user=session_user AND r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolbypassrls AND NOT r.rolcreaterole
 AND NOT r.rolcreatedb AND NOT r.rolreplication AND NOT r.rolinherit AND r.datdba<>r.oid
 AND NOT has_database_privilege(r.oid,r.database_oid,'CREATE')
 AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR (m.roleid=r.oid AND NOT (
    m.grantor=10 AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
    AND EXISTS(SELECT 1 FROM pg_roles o WHERE o.oid=m.member AND o.rolname='postgres' AND o.rolcreaterole AND o.rolbypassrls AND NOT o.rolsuper))))
 AND NOT EXISTS(SELECT 1 FROM pg_namespace n WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
       AND has_schema_privilege(r.oid,n.oid,'CREATE,USAGE WITH GRANT OPTION'))
 AND NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f','S')
    AND (c.relowner=r.oid OR (NOT (n.nspname='wokker_vendor_v2' AND c.relname IN(SELECT name FROM expected) AND c.relkind='r')
      -- Same narrow inaccessible extension exception as existing Yandex attestation.
      AND NOT (n.nspname='extensions' AND c.relkind='v' AND c.relname IN ('pg_stat_statements','pg_stat_statements_info')
       AND EXISTS(SELECT 1 FROM pg_depend dep JOIN pg_extension ext ON ext.oid=dep.refobjid
            WHERE dep.classid='pg_class'::regclass AND dep.objid=c.oid AND dep.objsubid=0
            AND dep.refclassid='pg_extension'::regclass AND dep.refobjsubid=0 AND dep.deptype='e'
            AND ext.extname='pg_stat_statements' AND ext.extnamespace=n.oid)
       AND NOT has_schema_privilege(r.oid,n.oid,'USAGE,CREATE,USAGE WITH GRANT OPTION,CREATE WITH GRANT OPTION')
       AND has_table_privilege(r.oid,c.oid,'SELECT')
       AND NOT has_table_privilege(r.oid,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION')
       AND NOT has_any_column_privilege(r.oid,c.oid,'INSERT,UPDATE,REFERENCES,SELECT WITH GRANT OPTION'))
      AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(r.oid,c.oid,'SELECT,USAGE,UPDATE')
        ELSE (has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
              OR has_any_column_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')) END)))
 AND NOT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
     AND (p.proowner=r.oid OR (p.prosecdef AND has_schema_privilege(r.oid,n.oid,'USAGE') AND has_function_privilege(r.oid,p.oid,'EXECUTE'))))
 AND (SELECT count(*) FROM schema_owner s JOIN pg_namespace n ON n.oid=s.oid
   WHERE has_schema_privilege(r.oid,n.oid,'USAGE')
     AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) x WHERE x.grantee=0)
     AND NOT EXISTS(SELECT 1 FROM pg_roles a WHERE a.rolname IN('anon','authenticated','service_role','authenticator') AND has_schema_privilege(a.oid,n.oid,'USAGE')))=1
 AND (SELECT count(*) FROM expected e JOIN schema_owner s ON true JOIN pg_class c ON c.relnamespace=s.oid AND c.relname=e.name
   WHERE c.relkind='r' AND c.relowner=s.nspowner AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(c.oid)
    AND has_table_privilege(r.oid,c.oid,'SELECT')
    AND NOT has_table_privilege(r.oid,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION')
    AND NOT has_any_column_privilege(r.oid,c.oid,'INSERT,UPDATE,REFERENCES,SELECT WITH GRANT OPTION')
    AND (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid AND (r.oid=ANY(p.polroles) OR 0::oid=ANY(p.polroles)))=1
    AND EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='owner_projection_read' AND p.polcmd='r'
          AND p.polroles=ARRAY[r.oid] AND p.polpermissive AND pg_get_expr(p.polqual,p.polrelid)='true' AND p.polwithcheck IS NULL)
    AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) x WHERE x.grantee=0))=%s
 ) AS safe FROM r"""


def attest_projection(cur,config):
    cur.execute(_ATTEST,(list(TABLES),len(TABLES)))
    row=cur.fetchone()
    if not row or row.get("role")!=ROLE or row.get("database")!=config.dbname or row.get("safe") is not True:raise Unavailable


@contextmanager
def connection(*,environ=None,opener=None,primary_factory=None):
    c=configuration(environ)
    if not _slots.acquire(blocking=False):raise Unavailable
    db=None
    try:
        primary=primary_conn if primary_factory is None else primary_factory
        with primary() as origin,origin.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout='2s'")
            cur.execute("SET LOCAL lock_timeout='500ms'")
            lock=witness._primary_witness(cur,c,require_readonly=True)
            if lock is None:raise Unavailable
            fn=psycopg2.connect if opener is None else opener
            db=fn(host=c.host,port=c.port,dbname=c.dbname,user=c.username,password=c.password,
                  sslmode="verify-full",sslrootcert=c.ca_file,connect_timeout=3,
                  application_name="wokker-vendor-v2-reader",options="")
            db.set_session(readonly=True,isolation_level="REPEATABLE READ",autocommit=False)
            def attest(reader_cur):
                if not witness._dedicated_witness(reader_cur,lock):raise Unavailable
                attest_projection(reader_cur,c)
            # Projection enters the read-only transaction then calls attest
            # before reading any V2 rows. Never yield an unverified result.
            yield db,attest
            latest=configuration(environ)
            if not hmac.compare_digest(latest.fingerprint(),c.fingerprint()):raise Unavailable
    except (psycopg2.Error,OSError,witness.DedicatedUnavailable):raise Unavailable from None
    finally:
        if db is not None:db.close()
        _slots.release()
