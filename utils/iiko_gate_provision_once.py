"""One explicitly approved staged gate provisioning attempt. Default OFF.
Not a web route or a provider client. No business-data access. Never retries.
"""
import asyncio
from datetime import datetime,timezone,timedelta
from hashlib import sha256
import hmac
import logging
import os
from pathlib import Path
from uuid import UUID

from psycopg2.extensions import encrypt_password,make_dsn
from utils import iiko_shared_admission as gate,iiko_stoplists_cloud as cloud
from utils import iiko_stoplists_owner_preflight as owner
from utils import iiko_supabase_ca as ca_bundle
from utils.iiko_shared_admission_core import METHODS

FLAG="WOKKER_IIKO_GATE_PROVISION_ONCE"
UNTIL="WOKKER_IIKO_GATE_PROVISION_UNTIL"
REVISION="WOKKER_IIKO_GATE_PROVISION_APPROVED_REVISION"
PLAN_APPROVAL="WOKKER_IIKO_GATE_PROVISION_APPROVED_PLAN_SHA256"
DERIVED_OWNER_MODE="WOKKER_IIKO_GATE_PROVISION_DERIVED_OWNER"
_MARKER_DIRECTORY=Path("/data")
_STAGE="wokker-iiko-stage-v1:"
_STAGE_FINGERPRINT=r"""WITH records AS (
 SELECT 'table' k,t.relname n,t.relname s,jsonb_build_array(t.relkind,pg_get_userbyid(t.relowner),t.relrowsecurity,t.relforcerowsecurity,t.relacl::text) data
 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission' AND t.relkind IN ('r','p','v','m','f','S')
 UNION ALL
 SELECT 'column',t.relname,a.attname,jsonb_build_array(format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated,a.attacl::text,pg_get_expr(d.adbin,d.adrelid))
 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum>0 AND NOT a.attisdropped LEFT JOIN pg_attrdef d ON d.adrelid=t.oid AND d.adnum=a.attnum
 WHERE n.nspname='wokker_iiko_admission' AND t.relkind IN ('r','p','v','m','f','S')
 UNION ALL
 SELECT 'constraint',t.relname,c.conname,jsonb_build_array(pg_get_constraintdef(c.oid,true),c.convalidated)
 FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission'
 UNION ALL
 SELECT 'index',t.relname,i.relname,jsonb_build_array(pg_get_indexdef(i.oid),x.indisvalid,x.indisready)
 FROM pg_index x JOIN pg_class i ON i.oid=x.indexrelid JOIN pg_class t ON t.oid=x.indrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission'
 UNION ALL
 SELECT 'policy',tablename,policyname,jsonb_build_array(roles::text,cmd,permissive,qual,with_check)
 FROM pg_policies WHERE schemaname='wokker_iiko_admission'
 UNION ALL
 SELECT 'schema',n.nspname,n.nspname,jsonb_build_array(pg_get_userbyid(n.nspowner),n.nspacl::text)
 FROM pg_namespace n WHERE n.nspname='wokker_iiko_admission'
 UNION ALL
 SELECT 'function',p.proname,p.oid::text,jsonb_build_array(pg_get_functiondef(p.oid))
 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='wokker_iiko_admission' AND p.prokind IN ('f','p')
 UNION ALL
 SELECT 'trigger',t.relname,g.tgname,jsonb_build_array(pg_get_triggerdef(g.oid),g.tgenabled)
 FROM pg_trigger g JOIN pg_class t ON t.oid=g.tgrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission' AND NOT g.tgisinternal
)
SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(jsonb_build_array(k,n,s,data) ORDER BY k,n,s),'[]'::jsonb)::text,'UTF8')),'hex') FROM records"""
_LOG=logging.getLogger(__name__)


def _off():
    return (not gate.enabled() and os.getenv(gate.COMPANY_MODE,"0") in ("0","")
        and os.getenv(gate.CREATOR_MODE,"0") in ("0","") and os.getenv(cloud.FLAG,"0") in ("0",""))


def _approval(now):
    if not _off():
        raise ValueError()
    attempt=UUID(os.getenv(FLAG,""))
    expiry=datetime.fromisoformat(os.getenv(UNTIL,""))
    if not attempt.int or expiry.tzinfo is None or not now<expiry<=now+timedelta(minutes=20):
        raise ValueError()
    return attempt,expiry


def _approved_plan_hash():
    raw=os.getenv(cloud.PLAN_ENV,"")
    approved=os.getenv(PLAN_APPROVAL,"")
    digest=sha256(raw.encode()).hexdigest()
    if len(approved)!=64 or not hmac.compare_digest(approved,digest):
        raise ValueError()
    return digest


def _prepare(now):
    attempt,expiry=_approval(now)
    plan_hash=_approved_plan_hash()
    if os.getenv(cloud.REUSE_ROSTER_ENV)!="1" or os.getenv(cloud.AUTH_MODE_ENV)!="v2":
        raise ValueError()
    a,plan,authorization,cloud_fp,plan_fp=cloud._scope_config(cloud.source._aware(now),inspection_company=True)
    if UUID(os.getenv(REVISION,""))!=a.revision or owner._selection()!=frozenset(key for _,key in plan.organizations):
        raise ValueError()
    roster=gate._credentials("roster")
    sales=gate._credentials("sales")
    if authorization!=(cloud.AUTH_V2,roster) or not hmac.compare_digest(sales["apiKey"].encode(),roster["apiKey"].encode()):
        raise ValueError()
    binding=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY","")
    dsn=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DSN","")
    db=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB","")
    common=gate.company_key_fingerprint(roster["apiKey"],binding)
    store=gate.Store(dsn,db,a,cloud_fp,cloud_plan=plan_fp,lane="stoplists",
        company_key=common,reused_roster=gate.credential_fingerprint(roster,binding))
    password=gate.parse_dsn(dsn).get("password","")
    if len(password)<32 or len(password)>256 or not password.isascii() or any(c.isspace() for c in password):
        raise ValueError()
    limits=tuple(int(os.environ["WOKKER_IIKO_GATE_PROVISION_"+k]) for k in ("ACCOUNT_SECONDS","BUCKET_SECONDS","LEASE_SECONDS","LEDGER_LIMIT"))
    if not (1<=limits[0]<=300 and 1<=limits[1]<=3600 and 30<=limits[2]<=300 and 1000<=limits[3]<=1000000):
        raise ValueError()
    return attempt,expiry,store,gate.credential_fingerprint(sales,binding),password,limits,plan_hash


def _reserve(attempt,root):
    # No retries after crash, connection failure or uncertain commit. Only
    # a separately reviewed new attempt UUID may proceed after reconciliation.
    if not root.is_dir() or root.is_symlink():
        raise ValueError()
    p=root/("wokker-iiko-provision-"+str(attempt)+".attempt")
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        os.write(fd,b"attempt reserved; consult owner audit before any retry\n")
        os.fsync(fd)
    finally:
        os.close(fd)
    dfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def _assert_operator(cur):
    cur.execute("""SELECT current_user='postgres' AND session_user='postgres'
          AND r.rolcanlogin AND r.rolcreaterole AND NOT r.rolsuper AND d.datdba=r.oid
          AND current_setting('server_version_num')::int>=160000
          FROM pg_roles r JOIN pg_database d ON d.datname=current_database() WHERE r.rolname='postgres'""")
    if cur.fetchone()!=(True,):
        raise ValueError()


def _transition(cur,store,sales_fp,password,limits,verify_approval=lambda:None):
    """Fixed SQL transaction body; caller verifies real TLS and operator role.
    Synthetic tests invoke only on isolated PG. No endpoint exposes this.
    """
    _assert_operator(cur)
    cur.execute("SELECT pg_try_advisory_xact_lock(80340372051981)")
    if cur.fetchone()!=(True,):
        raise ValueError()
    for role in (gate.OWNER,gate.ROLE):
        store._verify_membership(cur,role,True)
        cur.execute("""SELECT NOT rolcanlogin AND NOT rolinherit AND NOT rolsuper AND NOT rolcreaterole
            AND NOT rolcreatedb AND NOT rolreplication AND NOT rolbypassrls
            AND NOT has_database_privilege(rolname,current_database(),'CREATE')
            FROM pg_roles WHERE rolname=%s""",(role,))
        if cur.fetchone()!=(True,):
            raise ValueError()
    store._verify_creator_scope(cur)
    cur.execute("""SELECT pg_get_userbyid(nspowner),obj_description(oid,'pg_namespace')
                    FROM pg_namespace WHERE nspname=%s""",(gate.SCHEMA,))
    row=cur.fetchone()
    if row is None or row[0]!=gate.OWNER or not isinstance(row[1],str) or not row[1].startswith(_STAGE):
        raise ValueError()
    cur.execute(_STAGE_FINGERPRINT)
    if row[1]!=_STAGE+cur.fetchone()[0]:
        raise ValueError()
    cur.execute("""SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=%s""",(gate.SCHEMA,))
    if cur.fetchone()!=(0,):
        raise ValueError()
    cur.execute("GRANT wokker_iiko_gate_owner TO postgres WITH ADMIN FALSE, INHERIT FALSE, SET TRUE GRANTED BY postgres")
    cur.execute("SET LOCAL ROLE wokker_iiko_gate_owner")
    for query in ("SELECT count(*) FROM wokker_iiko_admission.account","SELECT count(*) FROM wokker_iiko_admission.method",
                  "SELECT count(*) FROM wokker_iiko_admission.attempt"):
        cur.execute(query)
        if cur.fetchone()!=(0,):
            raise ValueError()
    verify_approval()
    cur.execute("""INSERT INTO wokker_iiko_admission.account
        (account,revision,active,credential_fingerprint,owner_verified,shared_verified,
         account_seconds,bucket_seconds,lease_seconds,ledger_limit,creator_admin_only,
         company_key_verified,company_key_fingerprint,roster_credential_fingerprint,
         cloud_credential_fingerprint,cloud_plan_fingerprint,cloud_owner_verified,cloud_reuses_roster_verified)
        VALUES(%s,%s,FALSE,%s,TRUE,TRUE,%s,%s,%s,%s,TRUE,TRUE,%s,%s,%s,%s,TRUE,TRUE)""",
        (str(store.authority.account),str(store.authority.revision),sales_fp,*limits,store.company_key,
         store.reused_roster,store.fingerprint,store.cloud_plan))
    if cur.rowcount!=1:
        raise ValueError()
    for bucket in sorted(set(METHODS.values())):
        cur.execute("INSERT INTO wokker_iiko_admission.method(account,bucket) VALUES(%s,%s)",(str(store.authority.account),bucket))
        if cur.rowcount!=1:
            raise ValueError()
    cur.execute("COMMENT ON SCHEMA wokker_iiko_admission IS 'wokker-iiko-provisioned-inactive-v1'")
    cur.execute("RESET ROLE")
    cur.execute("REVOKE wokker_iiko_gate_owner FROM postgres GRANTED BY postgres")
    store._verify_membership(cur,gate.OWNER,True)
    store._verify_creator_scope(cur)
    # SCRAM verifier, not raw password, is the sole password SQL parameter.
    # Hosted audit logging is not controlled by this process; never print it.
    verifier=encrypt_password(password,gate.ROLE,scope=cur,algorithm="scram-sha-256")
    if not verifier.startswith("SCRAM-SHA-256$"):
        raise ValueError()
    verify_approval()
    cur.execute("ALTER ROLE wokker_iiko_gate_runtime LOGIN PASSWORD %s",(verifier,))
    store._verify_membership(cur,gate.ROLE,True)
    verify_approval()


class DerivedOperatorRefused(ValueError):
    """Fixed internal rejection code, never a DSN or exception text."""


def _derive_operator_dsn(legacy_dsn):
    """Same exact existing pinned endpoint/project/user only. No fallback.
    This private return value is never returned by a route or printed.
    """
    import re
    try:
        cfg=gate.parse_dsn(legacy_dsn)
    except Exception:
        raise DerivedOperatorRefused("legacy_dsn_unparseable") from None
    project=os.getenv(gate.POOLER_PROJECT,"")
    host=os.getenv(gate.POOLER_HOST,"")
    database=os.getenv("WOKKER_IIKO_SHARED_ADMISSION_DB","")
    if (not re.fullmatch(r"[a-z0-9]{20}",project) or not database
            or (host and not re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com",host))):
        raise DerivedOperatorRefused("legacy_pins_unqualified")
    if cfg.get("dbname")!=database or not cfg.get("password"):
        raise DerivedOperatorRefused("legacy_credential_unqualified")
    if (any(cfg.get(k) for k in ("hostaddr","service","options","passfile","sslcert","sslkey","sslpassword"))
            or cfg.get("target_session_attrs","any")!="any"
            or "," in cfg.get("host","") or "," in cfg.get("port","")):
        raise DerivedOperatorRefused("legacy_parameters_unqualified")
    direct=(not host and cfg.get("host")=="db."+project+".supabase.co" and cfg.get("user")=="postgres"
            and cfg.get("port","5432")=="5432")
    pooler=(bool(re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com",host)) and cfg.get("host")==host
            and cfg.get("user")=="postgres."+project and cfg.get("port","5432") in ("5432","6543"))
    if not (direct or pooler):
        raise DerivedOperatorRefused("legacy_endpoint_unqualified")
    try:
        ca=ca_bundle.validated_path()
    except Exception:
        raise DerivedOperatorRefused("ca_unqualified") from None
    try:
        return make_dsn(host=cfg["host"],port=5432,dbname=database,user=cfg["user"],
                        password=cfg["password"],sslmode="verify-full",sslrootcert=ca)
    except Exception:
        raise DerivedOperatorRefused("strict_config_unqualified") from None


_DERIVED_REASONS=frozenset({"legacy_dsn_unparseable","legacy_pins_unqualified","legacy_credential_unqualified",
    "legacy_parameters_unqualified","legacy_endpoint_unqualified","ca_unqualified","strict_config_unqualified"})


def derived_operator_transport_off(legacy_dsn,*,detailed=False):
    """Distinct read-only proposed strict operator proof; no environment edits."""
    def refused(reason):
        result={"dsn_matches":False,"ca_matches":False,"tls_verified":False,
                "operator_role_verified":False,"provider_calls":0,"publication_allowed":False}
        if detailed:result["reason"]=reason
        return result
    if not _off():
        return refused("flags_not_off")
    try:
        dsn=_derive_operator_dsn(legacy_dsn)
    except DerivedOperatorRefused as exc:
        return refused(str(exc) if str(exc) in _DERIVED_REASONS else "inspection_unavailable")
    except Exception:
        return refused("inspection_unavailable")
    return owner.operator_transport_off(dsn,detailed=True) if detailed else owner.operator_transport_off(dsn)


def run_once(dsn):
    if not os.getenv(FLAG):
        return "off"
    try:
        prepared=_prepare(datetime.now(timezone.utc))
        attempt,expiry,store,sales_fp,password,limits,plan_hash=prepared
        derived=os.getenv(DERIVED_OWNER_MODE,"0")
        if derived not in ("0","","1"):
            raise ValueError()
        if derived=="1":
            dsn=_derive_operator_dsn(dsn)
        # The provisioner requires the real Amvera persistent mount, not a local
        # scratch folder that could disappear on the next restart.
        if not os.path.ismount(_MARKER_DIRECTORY):
            return "persistent_marker_unavailable"
        _reserve(attempt,_MARKER_DIRECTORY)
    except FileExistsError:
        return "reserved_manual_review"
    except Exception:
        return "unqualified"
    def verify():
        if (_approval(datetime.now(timezone.utc))!=(attempt,expiry)
                or UUID(os.getenv(REVISION,""))!=store.authority.revision
                or _approved_plan_hash()!=plan_hash
                or os.getenv(DERIVED_OWNER_MODE,"0")!=derived):
            raise ValueError()
    try:
        proof=owner.operator_transport_off(dsn)
        if not all(proof[k] is True for k in ("dsn_matches","ca_matches","tls_verified","operator_role_verified")):
            return "operator_unqualified_manual_review"
        verify()
        conn=gate.psycopg2.connect(dsn,connect_timeout=3)
        try:
            if conn.info.ssl_in_use is not True:
                return "operator_unqualified_manual_review"
            with conn,conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='2000ms'")
                cur.execute("SET LOCAL lock_timeout='500ms'")
                cur.execute("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                if cur.fetchone()!=(True,):
                    raise ValueError()
                cur.execute("SELECT current_setting('log_statement'),current_setting('pgaudit.log',true)")
                logging_policy=cur.fetchone()
                if logging_policy not in (("none",None),("none","none"),("none","")):
                    raise ValueError()
                _transition(cur,store,sales_fp,password,limits,verify)
            return "inactive_grant_committed_verify_separately"
        finally:
            conn.close()
    except Exception:
        # Never log exception, SQL, password, verifier, HMAC, IDs or retry.
        return "uncertain_manual_review"


async def provision_once_context(app):
    task=None
    if os.getenv(FLAG):
        from config import DB_URL
        async def run():
            status=await asyncio.to_thread(run_once,DB_URL)
            _LOG.info("iiko gate provision: %s",status)
        task=asyncio.create_task(run())
    try:
        yield
    finally:
        if task is not None and not task.done():
            # The persisted reservation survives stop/restart; SQL transaction
            # commits atomically or rolls back. Outcome requires manual proof.
            task.cancel()
