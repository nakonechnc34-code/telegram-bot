"""Dedicated, opt-in connection for verified iiko links only, never general DB fallback."""
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass,field
import hashlib
import hmac
import json
import os
import re
import secrets
from threading import BoundedSemaphore,Lock
from time import monotonic
from urllib.parse import urlsplit,unquote,parse_qsl

import psycopg2
from psycopg2.extras import RealDictCursor
from utils import dedicated_direct_pg as direct

URL_KEY="WOKKER_IIKO_REVIEW_DATABASE_URL"
MODE_KEY="WOKKER_IIKO_REVIEW_DB_MODE"
CA_KEY="WOKKER_IIKO_REVIEW_DB_CA_FILE"
ROLE_KEY="WOKKER_IIKO_REVIEW_DB_ROLE"
HOST_PIN="WOKKER_IIKO_REVIEW_DB_DIRECT_HOST"
DB_PIN="WOKKER_IIKO_REVIEW_DB_DIRECT_DATABASE"
CA_PIN="WOKKER_IIKO_REVIEW_DB_DIRECT_CA_SHA256"
VERDICTS=frozenset({"not_configured","dedicated_candidate","dedicated_ready","operator_review"})
_pepper=secrets.token_bytes(32)
_slots=BoundedSemaphore(2)
_health_lock=Lock()
_failed_until=0.0
_FAILURE_COOLDOWN=30.0


class DedicatedUnavailable(RuntimeError):
    def __init__(self):super().__init__("dedicated connection unavailable")


class InvalidConfiguration(DedicatedUnavailable):
    pass


@dataclass(frozen=True,repr=False)
class Config:
    host:str
    port:int
    dbname:str
    username:str
    password:str=field(repr=False)
    mode:str
    ca_file:str
    role:str
    ca_sha256:str|None=None

    def fingerprint(self):
        return hmac.new(_pepper,json.dumps([self.host,self.port,self.dbname,self.username,self.password,
                    self.mode,self.ca_file,self.role,self.ca_sha256],ensure_ascii=True,separators=(",",":")).encode("ascii"),
                        hashlib.sha256).digest()


def configuration(environ=None):
    """No connection/file read; accepts only one explicit TLS-verified endpoint."""
    env=os.environ if environ is None else environ
    url=env.get(URL_KEY)
    if not url and not any(env.get(k) for k in (MODE_KEY,CA_KEY,ROLE_KEY,HOST_PIN,DB_PIN,CA_PIN)):
        return None
    try:
        mode,ca,role=env.get(MODE_KEY),env.get(CA_KEY),env.get(ROLE_KEY)
        if type(url) is not str or len(url)>4096 or any(ord(c)<32 or ord(c)==127 for c in url):
            raise ValueError
        if mode not in ("direct","session","direct-custom") or not isinstance(ca,str) or not ca.startswith("/") or len(ca)>512 or any(ord(c)<32 or ord(c)==127 for c in ca):
            raise ValueError
        if not isinstance(role,str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,62}",role):
            raise ValueError
        u=urlsplit(url)
        if u.scheme!="postgresql" or u.fragment or u.port!=5432 or not u.hostname or not u.username or not u.password:
            raise ValueError
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+",u.hostname):
            raise ValueError
        # WOKKER uses Supabase Cloud only. Never send DB credentials to an
        # arbitrary host while trying to prove database identity.
        if mode=="direct" and not re.fullmatch(r"db\.[a-z0-9]{20}\.supabase\.co",u.hostname):
            raise ValueError
        if mode=="session" and not re.fullmatch(r"aws-[0-9]{1,3}-[a-z]{2}(?:-gov)?-[a-z]+-[0-9]\.pooler\.supabase\.com",u.hostname):
            raise ValueError
        if (u.query or mode=="direct-custom") and parse_qsl(u.query,strict_parsing=True)!=[("sslmode","verify-full")]:
            raise ValueError
        raw=(u.username,u.password,u.path[1:])
        if any(re.search(r"%(?![0-9a-fA-F]{2})",v) for v in raw):raise ValueError
        vals=[unquote(v,errors="strict") for v in raw]
        if any(not v or any(ord(c)<32 or ord(c)==127 for c in v) for v in vals):
            raise ValueError
        user,pwd,db=vals
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}",user) or not re.fullmatch(r"[A-Za-z0-9_-]{1,63}",db):
            raise ValueError
        if (mode in ("direct","direct-custom") and user!=role) or (mode=="session" and not re.fullmatch(re.escape(role)+r"\.[a-z0-9]{20}",user)):
            raise ValueError
        digest=None
        if mode=="direct-custom":
            digest=env.get(CA_PIN)
            direct.validate_pins(env.get(HOST_PIN),env.get(DB_PIN),digest,actual_host=u.hostname,actual_db=db)
        elif any(env.get(k) for k in (HOST_PIN,DB_PIN,CA_PIN)):
            raise ValueError
        return Config(u.hostname,5432,db,user,pwd,mode,ca,role,digest)
    except (TypeError,ValueError,UnicodeError,AttributeError):
        raise InvalidConfiguration() from None


_IDENTITY="""SELECT r.rolname::text AS principal,current_database() AS database,
       d.oid::bigint AS database_oid,
       (current_user=session_user AND r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolbypassrls
       AND NOT r.rolcreaterole AND NOT r.rolcreatedb AND NOT r.rolreplication
       AND NOT (r.rolname IN ('postgres','anon','authenticated','service_role','authenticator',
          'supabase_admin','supabase_auth_admin','supabase_storage_admin') OR left(r.rolname,3)='pg_')
       AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)
       AND d.datdba<>r.oid AND NOT has_database_privilege(r.oid,d.oid,'CREATE')
       -- Least privilege across ALL non-system schemas, including auth/storage
       -- and unrelated objects in either private schema. Existing inherited or
       -- PUBLIC default grants are a reason for operator review, not to waive
       -- this guard or weaken the rest of the database.
       AND NOT EXISTS(SELECT 1 FROM pg_namespace n
          WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
          AND has_schema_privilege(r.oid,n.oid,'CREATE,USAGE WITH GRANT OPTION'))
       AND NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
          AND c.relkind IN ('r','p','v','m','f','S')
          AND NOT (n.nspname='wokker_review_private' AND c.relname='roster_link_review' AND c.relkind='r')
          AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(r.oid,c.oid,'SELECT,USAGE,UPDATE')
              ELSE (has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                    OR has_any_column_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')) END)
       AND NOT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
          WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
          AND p.prosecdef AND p.oid IS DISTINCT FROM
              to_regprocedure('wokker_review_acl.guard_approval(bigint,text,text,bigint)')::oid
          AND has_function_privilege(r.oid,p.oid,'EXECUTE'))) AS safe
FROM pg_roles r JOIN pg_database d ON d.datname=current_database() WHERE r.rolname=current_user"""

_OBJECTS="""WITH objects AS (
 SELECT to_regnamespace('wokker_review_private') AS store_schema,
        to_regnamespace('wokker_review_acl') AS guard_schema,
        to_regclass('wokker_review_private.roster_link_review') AS store,
        to_regprocedure('wokker_review_acl.guard_approval(bigint,text,text,bigint)') AS approve
), runtime AS (SELECT oid FROM pg_roles WHERE rolname=current_user)
SELECT o.store_schema IS NULL AND o.guard_schema IS NULL AND o.store IS NULL AS unprovisioned,
   COALESCE(o.store_schema IS NOT NULL AND o.guard_schema IS NOT NULL AND c.oid IS NOT NULL
       AND c.relowner<>r.oid AND EXISTS (SELECT 1 FROM pg_namespace n JOIN pg_roles owner ON owner.oid=n.nspowner
           WHERE n.oid=o.store_schema AND n.nspowner=c.relowner AND NOT owner.rolcanlogin)
       AND EXISTS (SELECT 1 FROM pg_namespace n JOIN pg_roles owner ON owner.oid=n.nspowner
           WHERE n.oid=o.guard_schema AND NOT owner.rolcanlogin AND n.nspowner<>r.oid)
       AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(c.oid)
       AND has_schema_privilege(r.oid,o.store_schema,'USAGE') AND has_schema_privilege(r.oid,o.guard_schema,'USAGE')
       AND NOT has_schema_privilege(r.oid,o.store_schema,'CREATE,USAGE WITH GRANT OPTION')
       AND NOT has_schema_privilege(r.oid,o.guard_schema,'CREATE,USAGE WITH GRANT OPTION')
       AND has_table_privilege(r.oid,c.oid,'SELECT') AND has_table_privilege(r.oid,c.oid,'INSERT')
       AND NOT has_table_privilege(r.oid,c.oid,'UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION')
       AND NOT has_any_column_privilege(r.oid,c.oid,'UPDATE,REFERENCES,SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION')
       AND (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid)=2
       AND EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='roster_link_read'
          AND p.polcmd='r' AND p.polpermissive AND p.polroles=ARRAY[r.oid]
          AND pg_get_expr(p.polqual,p.polrelid)='true' AND p.polwithcheck IS NULL)
       AND EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='roster_link_insert'
          AND p.polcmd='a' AND p.polpermissive AND p.polroles=ARRAY[r.oid]
          AND pg_get_expr(p.polwithcheck,p.polrelid)='true' AND p.polqual IS NULL)
       AND NOT EXISTS(SELECT 1 FROM pg_namespace n,LATERAL aclexplode(CASE WHEN n.nspacl IS NULL THEN acldefault('n',n.nspowner) WHEN cardinality(n.nspacl)>0 THEN n.nspacl END) acl
          WHERE n.oid IN(o.store_schema,o.guard_schema) AND acl.grantee=0)
       AND NOT EXISTS(SELECT 1 FROM aclexplode(CASE WHEN c.relacl IS NULL THEN acldefault('r',c.relowner) WHEN cardinality(c.relacl)>0 THEN c.relacl END) acl WHERE acl.grantee=0)
       AND NOT EXISTS(SELECT 1 FROM pg_attribute a,LATERAL aclexplode(CASE WHEN cardinality(a.attacl)>0 THEN a.attacl END) acl
          WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped AND acl.grantee=0)
       AND o.approve IS NOT NULL
       AND NOT EXISTS(SELECT 1 FROM pg_proc p,LATERAL aclexplode(CASE WHEN p.proacl IS NULL THEN acldefault('f',p.proowner) WHEN cardinality(p.proacl)>0 THEN p.proacl END) acl
          WHERE p.pronamespace IN(o.store_schema,o.guard_schema) AND acl.grantee=0)
       AND (SELECT count(*) FROM pg_proc p JOIN pg_roles owner ON owner.oid=p.proowner
              WHERE p.oid=o.approve AND p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog']
              AND NOT owner.rolcanlogin AND NOT owner.rolsuper AND NOT owner.rolbypassrls
              AND p.proowner<>r.oid AND has_function_privilege(r.oid,p.oid,'EXECUTE')
              AND NOT has_function_privilege(r.oid,p.oid,'EXECUTE WITH GRANT OPTION'))=1
       AND NOT EXISTS(SELECT 1 FROM pg_proc p WHERE p.pronamespace=o.guard_schema
                      AND p.oid<>o.approve AND has_function_privilege(r.oid,p.oid,'EXECUTE'))
       AND NOT EXISTS(SELECT 1 FROM pg_proc p WHERE p.pronamespace=o.store_schema
                      AND has_function_privilege(r.oid,p.oid,'EXECUTE'))
       AND NOT EXISTS(SELECT 1 FROM pg_roles api WHERE api.rolname IN ('anon','authenticated','service_role','authenticator')
          AND (has_schema_privilege(api.oid,o.store_schema,'USAGE') OR has_schema_privilege(api.oid,o.guard_schema,'USAGE')
          OR has_table_privilege(api.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
          OR has_any_column_privilege(api.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
          OR has_function_privilege(api.oid,o.approve,'EXECUTE')))
       ,false) AS ready
FROM objects o CROSS JOIN runtime r LEFT JOIN pg_class c ON c.oid=o.store"""


def _identity(cur,config):
    cur.execute(_IDENTITY)
    row=cur.fetchone()
    if not row or row.get("safe") is not True or row.get("principal")!=config.role or row.get("database")!=config.dbname:
        return None
    if type(row.get("database_oid")) is not int or row["database_oid"]<=0:
        return None
    return row["database"],row["database_oid"],row["principal"]


def _objects(cur):
    cur.execute(_OBJECTS)
    row=cur.fetchone()
    if not row or type(row.get("unprovisioned")) is not bool or type(row.get("ready")) is not bool:
        return "operator_review"
    if row["ready"] and not row["unprovisioned"]:
        return "dedicated_ready"
    if row["unprovisioned"] and not row["ready"]:
        return "dedicated_candidate"
    return "operator_review"


def _note_technical_failure(exc):
    global _failed_until
    if (isinstance(exc,(OSError,psycopg2.OperationalError,psycopg2.InterfaceError))
            or getattr(exc,'pgcode',None) in ('57014','55P03','57P01','53300')):
        with _health_lock:
            _failed_until=max(_failed_until,monotonic()+_FAILURE_COOLDOWN)


@contextmanager
def _open(config,*,read_only,serializable,opener):
    with _health_lock:
        if monotonic()<_failed_until:
            raise DedicatedUnavailable()
    if not _slots.acquire(blocking=False):
        raise DedicatedUnavailable()
    connection=None
    try:
        fn=psycopg2.connect if opener is None else opener
        # All libpq parameters fixed, no arbitrary URI options or shared DSN fallback.
        custom=config.mode=="direct-custom"
        with (direct.pinned_ca(config.ca_file,config.ca_sha256) if custom else nullcontext(config.ca_file)) as rootcert:
            connection=fn(host=config.host,port=config.port,dbname=config.dbname,user=config.username,
                          password=config.password,sslmode="verify-full",sslrootcert=rootcert,
                          connect_timeout=3,application_name="wokker-iiko-review",options="",
                          **({"gssencmode":"disable"} if custom else {}))
        connection.set_session(readonly=read_only,
                               isolation_level="SERIALIZABLE" if serializable else "REPEATABLE READ",
                               autocommit=False)
        with connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET LOCAL search_path=pg_catalog")
            cur.execute("SET LOCAL statement_timeout='2s'")
            cur.execute("SET LOCAL lock_timeout='500ms'")
            if custom:
                direct.require_backend_tls(cur,mapping=True)
            yield cur
        connection.commit()
    except (psycopg2.Error,OSError) as exc:
        _note_technical_failure(exc)
        raise DedicatedUnavailable() from None
    finally:
        if connection is not None:
            try:connection.rollback()
            except Exception:pass
            try:connection.close()
            except Exception:pass
        _slots.release()


def _primary_witness(primary_cur,config,*,require_readonly):
    if primary_cur is None:
        raise DedicatedUnavailable()
    key=secrets.randbelow(2**63-1)+1
    try:
        # Fixed catalog/advisory SQL only; actual primary must be a bounded
        # caller-owned transaction. This never updates data or reads private links.
        primary_cur.execute("""WITH status AS (SELECT
            (NOT %s OR current_setting('transaction_read_only')='on')
            AND EXISTS(SELECT 1 FROM pg_settings WHERE name='statement_timeout' AND unit='ms'
                       AND setting::bigint BETWEEN 1 AND 2000) AS safe)
            SELECT safe,current_database() AS database,
              CASE WHEN safe THEN pg_try_advisory_xact_lock(%s::bigint) ELSE false END AS held FROM status""",
                            (require_readonly,key))
        row=primary_cur.fetchone()
        if not row or row.get("safe") is not True or row.get("held") is not True:
            raise DedicatedUnavailable()
        if row.get("database")!=config.dbname:
            return None
        return key
    except (psycopg2.Error,OSError,TypeError,AttributeError,ValueError):
        raise DedicatedUnavailable() from None


def _dedicated_witness(cur,key):
    # A conflict with the fresh random lock held by the independent primary
    # transaction is positive database-local evidence. No guessed hostname/OID.
    cur.execute("SELECT pg_try_advisory_xact_lock(%s::bigint) AS acquired",(key,))
    row=cur.fetchone()
    return bool(row and row.get("acquired") is False)


def preflight(primary_cur,*,opener=None,environ=None):
    """Explicit authorized primary READ ONLY cursor, 2s limit owned by route.

    No DB writes, credentials/names/OIDs never returned. Operational calls
    perform their own fresh proof, so no sticky worker/restore trust exists.
    """
    try:config=configuration(environ)
    except InvalidConfiguration:return "operator_review"
    if config is None:return "not_configured"
    key=_primary_witness(primary_cur,config,require_readonly=True)
    if key is None:return "operator_review"
    with _open(config,read_only=True,serializable=False,opener=opener) as cur:
        if _identity(cur,config) is None or not _dedicated_witness(cur,key):
            return "operator_review"
        return _objects(cur)


@contextmanager
def transaction(*,read_only,serializable,primary_cur=None,opener=None,environ=None):
    """Private link-only transaction, no fallback.

    Caller owns and keeps open its already-authorized real primary transaction
    with statement timeout <=2s. It may have ordinary shared authorization
    locks; witness itself is read-only. Same-db proof is fresh for EVERY low
    connection, including after process restart/config change/restore.
    """
    if type(read_only) is not bool or type(serializable) is not bool or not (read_only or serializable):
        raise DedicatedUnavailable()
    config=configuration(environ)
    if config is None:raise DedicatedUnavailable()
    key=_primary_witness(primary_cur,config,require_readonly=False)
    if key is None:raise DedicatedUnavailable()
    with _open(config,read_only=read_only,serializable=serializable,opener=opener) as cur:
        if (_identity(cur,config) is None or not _dedicated_witness(cur,key)
                or _objects(cur)!="dedicated_ready"):
            raise DedicatedUnavailable()
        yield cur
        # Recheck exact live config before commit; never write on drift.
        latest=configuration(environ)
        if latest is None or not hmac.compare_digest(latest.fingerprint(),config.fingerprint()):
            raise DedicatedUnavailable()
