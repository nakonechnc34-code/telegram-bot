"""Default-OFF AdminVPS transport for the three restricted sender roles only.

No fallback to legacy DATABASE_URL or the Supabase pooler. No topology change,
delivery enablement, provisioning, or migration is performed here.
"""
import base64
import hashlib
import hmac
import os
import re
import ssl
from urllib.parse import unquote, urlsplit

FLAG = "WOKKER_NOTIFICATION_DB_DIRECT_ENABLED"
HOST = "WOKKER_NOTIFICATION_DB_DIRECT_HOST"
CA_SHA256 = "WOKKER_NOTIFICATION_DB_DIRECT_CA_SHA256"
ROLES = {
    "wokker_push_news_sender": (
        "wokker_push_runtime.take_news()",
        "wokker_push_runtime.finish_news(bigint,bigint,bigint,text)",
        "wokker_push_runtime.take_news_with_position_policy()",
        "wokker_work.android_news(bigint)",
        "wokker_provider_quiescence_review.news_reserve(uuid,uuid,uuid,uuid)",
        "wokker_provider_quiescence_review.news_finish(uuid,uuid,uuid,uuid,text)"),
    "wokker_push_schedule_sender": (
        "wokker_push_schedule.take_schedule()",
        "wokker_push_schedule.finish_schedule(bigint,bigint,bigint,text)",
        "wokker_work.android_schedule(date,bigint)",
        "wokker_provider_quiescence_review.schedule_reserve(uuid,uuid,uuid,uuid)",
        "wokker_provider_quiescence_review.schedule_finish(uuid,uuid,uuid,uuid,text)"),
    "wokker_push_ios_sender": (
        "wokker_work.ios_take(text,text,date)",
        "wokker_work.ios_finish(uuid,text)",
        "wokker_provider_quiescence_review.ios_reserve(uuid,uuid,uuid,uuid)",
        "wokker_provider_quiescence_review.ios_finish(uuid,uuid,uuid,uuid,text)"),
}
_ERROR = "Direct notification database unavailable"
# No inherited libpq / asyncpg target or startup-options overrides.
_OVERRIDES = ("PGHOST", "PGHOSTADDR", "PGPORT", "PGDATABASE", "PGUSER",
    "PGPASSWORD", "PGPASSFILE", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS",
    "PGSSLMODE", "PGSSLROOTCERT", "PGSSLCERT", "PGSSLKEY", "PGSSLCRL",
    "PGSSLCRLDIR", "PGSSLSNI", "PGSSLNEGOTIATION", "PGGSSENCMODE",
    "PGTARGETSESSIONATTRS", "PGCONNECT_TIMEOUT", "PGAPPNAME")

_ATTEST = """
SELECT current_user=$1 AND session_user=$1 AND current_database()=$2
 AND (SELECT ssl AND version IN ('TLSv1.2','TLSv1.3')
      FROM pg_catalog.pg_stat_ssl WHERE pid=pg_backend_pid()) IS TRUE
 AND EXISTS(SELECT FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
    AND r.rolcanlogin AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole
        OR r.rolcreatedb OR r.rolreplication)
    AND NOT EXISTS(SELECT FROM pg_catalog.pg_roles g WHERE g.oid<>r.oid
        AND (pg_catalog.pg_has_role(g.oid,'MEMBER') OR pg_catalog.pg_has_role(g.oid,'SET'))))
 AND NOT pg_catalog.has_database_privilege(current_database(),'CREATE')
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_namespace n
    WHERE n.nspname NOT IN ('pg_catalog','information_schema')
      AND n.nspname !~ '^pg_' AND pg_catalog.has_schema_privilege(n.oid,'CREATE'))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname !~ '^pg_'
      AND c.relkind IN ('r','p','v','m','f','S')
      AND (CASE WHEN c.relkind='S' THEN
          pg_catalog.has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE')
        ELSE pg_catalog.has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
          OR pg_catalog.has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER') END))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname !~ '^pg_'
      AND p.prosecdef AND pg_catalog.has_schema_privilege(n.oid,'USAGE')
      AND pg_catalog.has_function_privilege(p.oid,'EXECUTE')
      AND (NOT (pg_catalog.format('%I.%I(%s)',n.nspname,p.proname,
                   pg_catalog.replace(pg_catalog.oidvectortypes(p.proargtypes),', ',','))=ANY($3::text[]))
        OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog']
        OR EXISTS(SELECT FROM pg_catalog.aclexplode(
              COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
             WHERE a.privilege_type='EXECUTE' AND (a.grantee NOT IN
              (p.proowner,(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user))
                OR (a.is_grantable AND a.grantee<>p.proowner)))))
"""


def direct_mode(env):
    raw = env.get(FLAG, "0")
    if raw not in ("", "0", "1"):
        raise ValueError(_ERROR)
    return raw == "1"


def direct_config(dsn, database, *, expected_role, env, ca_pem, ca_b64):
    """Call only in explicit direct mode; return fully explicit asyncpg options."""
    try:
        if (not direct_mode(env) or expected_role not in ROLES
                or any(os.environ.get(k) or env.get(k) for k in _OVERRIDES)
                or not isinstance(dsn, str) or not dsn or len(dsn)>2048
                or any(ord(c)<33 or ord(c)==127 for c in dsn)
                or not isinstance(database,str) or not re.fullmatch(r"[a-zA-Z0-9_]{1,63}",database)):
            raise ValueError()
        p=urlsplit(dsn)
        host=env.get(HOST)
        password=unquote(p.password or "")
        if (not isinstance(host,str) or len(host)>253
                or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*",host)
                or host.endswith(".supabase.com") or host.endswith(".supabase.co")
                or p.scheme not in ("postgresql","postgres") or p.hostname!=host or p.port!=5432
                or unquote(p.username or "")!=expected_role or not password
                or any(ord(c)<32 or ord(c)==127 for c in password)
                or p.path!="/"+database or p.query not in ("","sslmode=verify-full") or p.fragment):
            raise ValueError()
        if bool(ca_pem)==bool(ca_b64):
            raise ValueError()
        if ca_b64:
            if len(ca_b64)>43692:
                raise ValueError()
            ca_pem=base64.b64decode(ca_b64,validate=True).decode("ascii")
        pin=env.get(CA_SHA256)
        if (len(ca_pem)>32768 or not isinstance(pin,str)
                or not re.fullmatch(r"[a-f0-9]{64}",pin)
                or not hmac.compare_digest(hashlib.sha256(ca_pem.encode("ascii")).hexdigest(),pin)):
            raise ValueError()
        # Do not load public/system roots: trust only the supplied dedicated CA.
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.minimum_version=ssl.TLSVersion.TLSv1_2
        tls.load_verify_locations(cadata=ca_pem)
        if not tls.check_hostname or tls.verify_mode!=ssl.CERT_REQUIRED or tls.cert_store_stats()["x509_ca"]<1:
            raise ValueError()
        return dict(host=host,port=5432,user=expected_role,password=password,database=database,ssl=tls)
    except Exception:
        raise ValueError(_ERROR) from None


async def attest(conn, role, database):
    """Metadata only; refuse every connection with wrong identity, TLS, or ACL."""
    try:
        async with conn.transaction(readonly=True,isolation="repeatable_read"):
            if await conn.fetchval(_ATTEST,role,database,list(ROLES[role]),timeout=3) is not True:
                raise RuntimeError(_ERROR)
    except Exception:
        raise RuntimeError(_ERROR) from None


def pool_options(config):
    role,database=config["user"],config["database"]
    async def verify(conn):
        await attest(conn,role,database)
    # Init checks new physical connections, setup checks each checkout, even
    # after a role/ACL change. Existing per-lane schema/function gates still run.
    return dict(config,init=verify,setup=verify)
