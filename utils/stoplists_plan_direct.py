"""Default-OFF direct stop-list persistence, independent feature LOGIN.

The authenticated portal actor is still trusted application context, not a
per-user PostgreSQL identity. No credentials, source calls or DDL here.
"""
from contextlib import contextmanager
import hmac
import os
from tempfile import NamedTemporaryFile

import psycopg2
from psycopg2.extensions import parse_dsn
from utils import direct_database_tls as primary

FLAG="WOKKER_STOPLIST_DRAFT_DIRECT_ENABLED"
DSN="WOKKER_STOPLIST_DRAFT_DATABASE_URL"
RUNTIME="wokker_stoplist_plan_runtime"
WRITER="wokker_stoplist_plan_writer"
OWNER="wokker_stoplist_plan_owner"
DEFINER="wokker_stoplist_scope_definer"
_ERROR="direct draft storage unavailable"
_POLICY_EXPR="(owner_user_id = (NULLIF(current_setting(\'wokker.stoplists_actor\'::text, true), \'\'::text))::bigint)"
_SCOPE_BODY="""
BEGIN
    IF actor IS NULL OR actor=0 OR lock_catalog IS NULL THEN
        RAISE EXCEPTION 'owner scope unavailable' USING ERRCODE='42501';
    END IF;
    PERFORM 1 FROM public.users u WHERE u.user_id=actor AND u.is_super_admin IS TRUE
        AND NOT COALESCE(u.is_fired,FALSE)
        AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость' FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'owner scope unavailable' USING ERRCODE='42501'; END IF;
    IF lock_catalog THEN
        RETURN QUERY SELECT r.key::text,r.name::text,u.user_id::bigint,u.full_name::text
          FROM public.restaurants r LEFT JOIN public.users u
          ON r.territory_manager_id=u.user_id AND NOT COALESCE(u.is_fired,FALSE)
          AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
          WHERE lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
          AND lower(btrim(r.key)) NOT IN ('','office','офис')
          AND lower(btrim(r.name)) NOT IN ('','office','офис')
          ORDER BY r.sort,r.name,r.key LIMIT 501 FOR SHARE OF r;
    ELSE
        RETURN QUERY SELECT r.key::text,r.name::text,u.user_id::bigint,u.full_name::text
          FROM public.restaurants r LEFT JOIN public.users u
          ON r.territory_manager_id=u.user_id AND NOT COALESCE(u.is_fired,FALSE)
          AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
          WHERE lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
          AND lower(btrim(r.key)) NOT IN ('','office','офис')
          AND lower(btrim(r.name)) NOT IN ('','office','офис')
          ORDER BY r.sort,r.name,r.key LIMIT 501;
    END IF;
END;
"""

_ADMIT="""
WITH runtime AS (SELECT * FROM pg_catalog.pg_roles WHERE rolname=%s),
 writer AS (SELECT * FROM pg_catalog.pg_roles WHERE rolname=%s),
 definer AS (SELECT * FROM pg_catalog.pg_roles WHERE rolname=%s),
 owner_role AS (SELECT * FROM pg_catalog.pg_roles WHERE rolname=%s),
 expected_scope AS (SELECT %s::text AS expr),
 plan AS (SELECT c.* FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='wokker_stoplists_plan' AND c.relname='plan_drafts' AND c.relkind='r'),
 fn AS (SELECT p.*,n.nspowner,n.nspacl FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='wokker_stoplists_plan' AND p.proname='direct_catalog'
      AND p.proargtypes='20 16'::oidvector)
SELECT current_user=(SELECT rolname FROM runtime) AND session_user=current_user
 AND current_database()=%s
 AND (SELECT ssl AND version IN ('TLSv1.2','TLSv1.3')
      FROM pg_catalog.pg_stat_ssl WHERE pid=pg_backend_pid()) IS TRUE
 AND EXISTS(SELECT FROM runtime WHERE rolcanlogin AND NOT (rolsuper OR rolbypassrls OR rolinherit
              OR rolcreaterole OR rolcreatedb OR rolreplication))
 AND EXISTS(SELECT FROM definer WHERE NOT (rolcanlogin OR rolsuper OR rolbypassrls OR rolinherit
              OR rolcreaterole OR rolcreatedb OR rolreplication))
 AND (SELECT count(*)=1 AND bool_and(m.roleid=(SELECT oid FROM writer)
     AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option)
      FROM pg_catalog.pg_auth_members m WHERE m.member=(SELECT oid FROM runtime))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_auth_members m
     WHERE m.roleid=(SELECT oid FROM runtime) OR m.member=(SELECT oid FROM definer)
        OR m.roleid=(SELECT oid FROM definer))
 AND (SELECT count(*)=1 AND bool_and(p.proowner=(SELECT oid FROM definer)
     AND p.nspowner=(SELECT oid FROM owner_role) AND p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog']
     AND p.prosrc=%s AND pg_catalog.has_function_privilege(p.oid,'EXECUTE')
     AND NOT EXISTS(SELECT FROM pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
       WHERE a.privilege_type='EXECUTE' AND (a.grantee NOT IN(p.proowner,(SELECT oid FROM runtime))
                     OR (a.is_grantable AND a.grantee<>p.proowner)))) FROM fn p)
 AND (SELECT count(*)=3 AND bool_and(p.polpermissive AND p.polroles=ARRAY[(SELECT oid FROM writer)]
      AND CASE p.polname
        WHEN 'plan_select_actor' THEN p.polcmd='r' AND p.polwithcheck IS NULL
           AND pg_catalog.pg_get_expr(p.polqual,p.polrelid) IS NOT DISTINCT FROM (SELECT expr FROM expected_scope)
        WHEN 'plan_insert_actor' THEN p.polcmd='a' AND p.polqual IS NULL
           AND pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid) IS NOT DISTINCT FROM (SELECT expr FROM expected_scope)
        WHEN 'plan_update_actor' THEN p.polcmd='w'
           AND pg_catalog.pg_get_expr(p.polqual,p.polrelid) IS NOT DISTINCT FROM (SELECT expr FROM expected_scope)
           AND pg_catalog.pg_get_expr(p.polwithcheck,p.polrelid) IS NOT DISTINCT FROM (SELECT expr FROM expected_scope)
        ELSE FALSE END) FROM pg_catalog.pg_policy p WHERE p.polrelid=(SELECT oid FROM plan))
 AND NOT EXISTS(SELECT FROM plan p CROSS JOIN LATERAL
        pg_catalog.aclexplode(coalesce(p.relacl,pg_catalog.acldefault('r',p.relowner))) a
        WHERE a.grantee NOT IN(p.relowner,(SELECT oid FROM writer))
             OR (a.grantee=(SELECT oid FROM writer) AND (a.is_grantable OR a.privilege_type<>'SELECT')))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_attribute a CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) acl
     WHERE a.attrelid=(SELECT oid FROM plan) AND (acl.grantee<>(SELECT oid FROM writer) OR acl.is_grantable
       OR NOT((acl.privilege_type='INSERT' AND a.attname IN ('id','owner_user_id','revision','plan'))
           OR (acl.privilege_type='UPDATE' AND a.attname IN ('revision','plan','updated_at')))))
 AND NOT pg_catalog.has_database_privilege(current_database(),'CREATE')
 AND NOT pg_catalog.has_database_privilege((SELECT oid FROM definer),current_database(),'CREATE')
 AND NOT pg_catalog.has_database_privilege((SELECT oid FROM writer),current_database(),'CREATE')
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_namespace n WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema'
       AND (pg_catalog.has_schema_privilege(n.oid,'CREATE')
            OR pg_catalog.has_schema_privilege((SELECT oid FROM definer),n.oid,'CREATE')
            OR pg_catalog.has_schema_privilege((SELECT oid FROM writer),n.oid,'CREATE')))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND c.relkind IN('r','p','v','m','f','S')
       AND CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege(c.oid,'USAGE,SELECT,UPDATE')
         ELSE pg_catalog.has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
            OR pg_catalog.has_table_privilege(c.oid,'DELETE,TRUNCATE,TRIGGER') END)
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND c.relkind IN('r','p','v','m','f','S')
       AND c.oid NOT IN(SELECT oid FROM plan)
       AND CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege((SELECT oid FROM writer),c.oid,'USAGE,SELECT,UPDATE')
         ELSE pg_catalog.has_any_column_privilege((SELECT oid FROM writer),c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
            OR pg_catalog.has_table_privilege((SELECT oid FROM writer),c.oid,'DELETE,TRUNCATE,TRIGGER') END)
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
       WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND p.prosecdef
       AND p.oid NOT IN(SELECT oid FROM fn)
       AND ((pg_catalog.has_schema_privilege(n.oid,'USAGE') AND pg_catalog.has_function_privilege(p.oid,'EXECUTE'))
         OR (pg_catalog.has_schema_privilege((SELECT oid FROM definer),n.oid,'USAGE')
             AND pg_catalog.has_function_privilege((SELECT oid FROM definer),p.oid,'EXECUTE'))
         OR (pg_catalog.has_schema_privilege((SELECT oid FROM writer),n.oid,'USAGE')
             AND pg_catalog.has_function_privilege((SELECT oid FROM writer),p.oid,'EXECUTE'))))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND c.relkind IN('r','p','v','m','f','S')
        AND CASE WHEN c.relkind='S' THEN pg_catalog.has_sequence_privilege((SELECT oid FROM definer),c.oid,'USAGE,SELECT,UPDATE')
         ELSE pg_catalog.has_table_privilege((SELECT oid FROM definer),c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
          OR EXISTS(SELECT FROM pg_catalog.pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
            AND (pg_catalog.has_column_privilege((SELECT oid FROM definer),c.oid,a.attnum,'INSERT,REFERENCES')
              OR (pg_catalog.has_column_privilege((SELECT oid FROM definer),c.oid,a.attnum,'SELECT')
                AND NOT(n.nspname='public' AND ((c.relname='users' AND a.attname IN ('user_id','is_super_admin','is_fired','position','full_name'))
                     OR (c.relname='restaurants' AND a.attname IN ('key','name','force_status','sort','territory_manager_id')))))
              OR (pg_catalog.has_column_privilege((SELECT oid FROM definer),c.oid,a.attnum,'UPDATE')
                AND NOT(n.nspname='public' AND ((c.relname='users' AND a.attname='user_id')
                       OR (c.relname='restaurants' AND a.attname='key')))))) END)
"""


def enabled():
    raw=os.getenv(FLAG,"0")
    if raw not in ("","0","1"):
        raise RuntimeError(_ERROR)
    primary_on=primary.enabled()
    # No accidental same-role fallback in direct primary mode.
    if primary_on != (raw=="1"):
        if primary_on or raw=="1":
            raise RuntimeError(_ERROR)
    return raw=="1"


def declared_ready():
    """UI reports preview-only if the direct transport is not configured."""
    try:
        if enabled():
            _target()  # local parse/pin checks only; no connection or provider
        return True
    except Exception:
        return False


def _target():
    if not enabled():
        raise RuntimeError(_ERROR)
    try:
        from config import DB_URL
        t=primary._target(DB_URL)
        cfg=parse_dsn(os.getenv(DSN,""))
        if (set(cfg)-primary._ALLOWED or cfg.get("host")!=t.host or cfg.get("port")!=str(t.port)
            or cfg.get("dbname")!=t.database or cfg.get("user")!=RUNTIME
            or not cfg.get("password") or len(cfg["password"])>4096
            or hmac.compare_digest(cfg["password"].encode(),t.password.encode())
            or cfg.get("sslmode")!="verify-full" or cfg.get("sslrootcert",t.ca_file)!=t.ca_file):
            raise ValueError()
        return t,cfg["password"]
    except Exception:
        raise RuntimeError(_ERROR) from None


@contextmanager
def connection():
    t,password=_target()
    db=None
    try:
        # CA snapshot is the exact already-pinned bytes, not a mutable path.
        with NamedTemporaryFile(prefix="wokker-stoplist-ca-") as ca:
            ca.write(t._checked_ca());ca.flush()
            db=psycopg2.connect(host=t.host,port=t.port,dbname=t.database,user=RUNTIME,password=password,
                sslmode="verify-full",sslrootcert=ca.name,ssl_min_protocol_version="TLSv1.2",
                gssencmode="disable",connect_timeout=3)
        if db.info.ssl_in_use is not True:
            raise RuntimeError(_ERROR)
    except Exception:
        if db is not None:db.close()
        raise RuntimeError(_ERROR) from None
    try:
        with db:
            with db.cursor() as cur:
                cur.execute("SET LOCAL search_path=pg_catalog; SET LOCAL lock_timeout='1s'; SET LOCAL statement_timeout='4s'; SET LOCAL idle_in_transaction_session_timeout='8s'")
                cur.execute(_ADMIT,(RUNTIME,WRITER,DEFINER,OWNER,_POLICY_EXPR,t.database,_SCOPE_BODY))
                if cur.fetchone()!=(True,):
                    raise RuntimeError(_ERROR)
            yield db
    finally:
        db.close()


def catalog_rows(cur,actor_id,lock=False):
    if type(actor_id) is not int or not -(2**63)<=actor_id<2**63 or actor_id==0:
        raise PermissionError()
    try:
        cur.execute("SELECT * FROM wokker_stoplists_plan.direct_catalog(%s,%s)",(actor_id,lock))
        rows=cur.fetchall()
    except psycopg2.errors.InsufficientPrivilege:
        raise PermissionError() from None
    if len(rows)>500:
        raise RuntimeError(_ERROR)
    return [{"key":key,"name":name,"territory":str(uid) if uid is not None else "",
             "territory_name":full_name if uid is not None else "Без территории"}
            for key,name,uid,full_name in rows]
