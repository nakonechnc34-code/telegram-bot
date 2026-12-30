"""Yandex-only connection with fresh same-database and role/schema attestation.

No primary DB fallback. The primary cursor is read-only and used solely for
a random transaction advisory-lock witness, never Yandex data or authorization.
"""
import hmac
import logging
import os
from contextlib import contextmanager, nullcontext
from threading import BoundedSemaphore, Lock
from time import monotonic
import psycopg2
from psycopg2.extras import RealDictCursor
from db import get_conn as primary_conn
from utils import iiko_review_connection as witness
from utils import dedicated_direct_pg as direct

_ENABLED="WOKKER_YANDEX_SCOPED_DB_ENABLED"
URL_KEY="WOKKER_YANDEX_DATABASE_URL"
MODE_KEY="WOKKER_YANDEX_DB_MODE"
CA_KEY="WOKKER_YANDEX_DB_CA_FILE"
ROLE_KEY="WOKKER_YANDEX_DB_ROLE"
HOST_PIN="WOKKER_YANDEX_DB_DIRECT_HOST"
DB_PIN="WOKKER_YANDEX_DB_DIRECT_DATABASE"
CA_PIN="WOKKER_YANDEX_DB_DIRECT_CA_SHA256"
_ROLE="wokker_yandex_runtime"
_slots=BoundedSemaphore(2)
_diagnostic_lock=Lock()
_diagnostic_last={}
_DIAGNOSTIC_PHASES=frozenset({"configuration","capacity","primary_witness","connect","dedicated_witness","role_attestation","guard_definition","operation","configuration_drift"})


def _report_failure(phase, exc=None):
    """Emit only fixed classifications, never DSNs, SQL, IDs or exception text."""
    if phase not in _DIAGNOSTIC_PHASES:
        return
    reason="unavailable"
    if exc is not None:
        code=getattr(exc,"pgcode",None)
        if code in ("28P01","28000"):
            reason="authentication"
        elif code in ("57014","55P03"):
            reason="timeout_or_lock"
        elif code=="42501":
            reason="permission"
        elif phase=="connect":
            message=str(exc).lower()
            if "password authentication failed" in message or "tenant or user not found" in message:
                reason="authentication"
            elif "certificate verify failed" in message or "ssl error" in message or "root certificate file" in message:
                reason="tls"
            elif "timeout expired" in message or "connection timed out" in message:
                reason="timeout_or_lock"
            elif "could not connect" in message or "connection refused" in message or "could not translate host name" in message:
                reason="network"
    key=(phase,reason)
    now=monotonic()
    with _diagnostic_lock:
        if now-_diagnostic_last.get(key,float("-inf"))<60:
            return
        _diagnostic_last[key]=now
    logging.getLogger(__name__).warning("Yandex DB unavailable phase=%s reason=%s",phase,reason)


class Unavailable(psycopg2.OperationalError):
    def __init__(self,phase=None):
        self.phase=phase
        super().__init__("Yandex dedicated connection unavailable")


def enabled(environ=None):
    env=os.environ if environ is None else environ
    return env.get(_ENABLED)=="1"


def configuration(environ=None):
    env=os.environ if environ is None else environ
    if not enabled(env) or env.get(ROLE_KEY)!=_ROLE:
        raise Unavailable()
    try:
        # Reuse the strict Supabase direct/session 5432 verify-full parser;
        # separate env keys, fixed role, no shared config/connection.
        config=witness.configuration({
            witness.URL_KEY:env.get(URL_KEY),witness.MODE_KEY:env.get(MODE_KEY),
            witness.CA_KEY:env.get(CA_KEY),witness.ROLE_KEY:env.get(ROLE_KEY),
            witness.HOST_PIN:env.get(HOST_PIN),witness.DB_PIN:env.get(DB_PIN),witness.CA_PIN:env.get(CA_PIN)})
    except witness.DedicatedUnavailable:
        raise Unavailable() from None
    if config is None:
        raise Unavailable()
    return config


_EXPECTED_GUARDS={
    "owner_active": "\n SELECT EXISTS(SELECT 1 FROM public.users u WHERE u.user_id=expected\n   AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE\n   AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'\n   AND NOT EXISTS(SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)\n   FOR SHARE OF u)\n",
    "owner_session": "\n SELECT EXISTS(SELECT 1 FROM public.users u JOIN public.web_sessions s ON s.user_id=u.user_id\n   WHERE u.user_id=expected AND s.token=session_key AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE\n   AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'\n   AND s.last_used_at>NOW()-interval '30 days'\n   AND NOT EXISTS(SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)\n   FOR SHARE OF u,s)\n",
    "active_points": "\n SELECT r.key::text,r.name::text,r.territory_manager_id::bigint FROM public.restaurants r\n WHERE lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')\n   AND lower(btrim(r.key)) NOT IN ('','office','офис')\n   AND lower(btrim(r.name)) NOT IN ('','office','офис')\n   AND (keys IS NULL OR r.key=ANY(keys))\n   AND (territory IS NULL OR r.territory_manager_id=territory)\n ORDER BY r.name,r.key LIMIT 201 FOR SHARE OF r\n",
    "territories": "\n SELECT u.user_id::bigint,u.full_name::text FROM public.users u WHERE NOT COALESCE(u.is_fired,FALSE)\n AND lower(btrim(COALESCE(u.position,'')))<>'тайный гость'\n AND NOT EXISTS(SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)\n AND EXISTS(SELECT FROM public.restaurants r\n    WHERE r.territory_manager_id=u.user_id\n    AND lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')\n    AND lower(btrim(r.key)) NOT IN ('','office','офис')\n    AND lower(btrim(r.name)) NOT IN ('','office','офис'))\n ORDER BY u.full_name,u.user_id LIMIT 201\n",
    "topic_conflict": "\n SELECT EXISTS(SELECT 1 FROM public.sales_telegram_schedules WHERE chat_id=chat AND topic_id=topic)\n     OR EXISTS(SELECT 1 FROM public.telegram_group_reminders WHERE chat_id=chat AND topic_id=topic)\n"
}

# Supabase SQL Editor on Windows can store the entire approved SQL body with
# CRLF rather than LF. Accept only the two exact, uniform representations of
# all five compiled-in bodies. Never strip whitespace, rewrite SQL tokens or
# accept a mixture of altered line endings.
_EXPECTED_GUARDS_CRLF={name:body.replace("\n","\r\n") for name,body in _EXPECTED_GUARDS.items()}


def _guard_definitions_match(actual):
    return actual==_EXPECTED_GUARDS or actual==_EXPECTED_GUARDS_CRLF


_SIGNATURES=["owner_active(bigint)","owner_session(bigint,text)","active_points(text[],bigint)","territories()","topic_conflict(bigint,integer)"]

_ATTEST="""WITH runtime AS (
 SELECT r.*,d.datdba,d.oid AS database_oid FROM pg_roles r
 JOIN pg_database d ON d.datname=current_database() WHERE r.rolname=current_user
), expected(schema_name,table_name,can_read,can_insert,can_update,can_delete) AS (VALUES
 ('wokker_vendor_reviews','binding',true,true,true,false),
 ('wokker_vendor_reviews','seen',true,true,true,false),
 ('wokker_vendor_reviews','source_status',true,true,true,true),
 ('wokker_vendor_reviews','source_proof_gate',true,true,true,false),
 ('wokker_vendor_reviews','map_cards',true,true,false,true),
 ('wokker_vendor_reviews','daily_snapshot',true,true,true,true),
 ('wokker_vendor_reviews','daily_counts',true,true,false,true),
 ('wokker_yandex_ratings','settings',true,true,true,false),
 ('wokker_yandex_ratings','binding',true,true,true,false),
 ('wokker_yandex_ratings','snapshot',true,true,true,false),
 ('wokker_yandex_ratings','dispatch',true,true,true,false),
 ('wokker_yandex_collector','credential',true,true,true,false),
 ('wokker_yandex_collector','audit',false,true,false,false),
 ('wokker_yandex_collector','alert_proof',true,true,true,false),
 ('wokker_vendor_reviews','daily_snapshot_all',true,true,true,true),
 ('wokker_vendor_reviews','daily_counts_all',true,true,false,true),
 ('wokker_yandex_health','settings',true,true,true,false),
 ('wokker_yandex_health','status',true,true,true,false),
 ('wokker_yandex_health','attempt',true,true,true,false)
 UNION ALL SELECT * FROM (VALUES
 ('wokker_vendor_reviews','order_observation_feed',true,true,true,false),
 ('wokker_vendor_reviews','order_observation_seen',true,true,true,false)
 ) AS observation_tables(schema_name,table_name,can_read,can_insert,can_update,can_delete)
 WHERE to_regclass('wokker_vendor_reviews.order_observation_feed') IS NOT NULL
    OR to_regclass('wokker_vendor_reviews.order_observation_seen') IS NOT NULL
 UNION ALL SELECT * FROM (VALUES
 ('wokker_vendor_reviews','order_observation_second_binding',true,true,true,false),
 ('wokker_vendor_reviews','order_observation_route',true,true,false,false)
 ) AS territory_tables(schema_name,table_name,can_read,can_insert,can_update,can_delete)
 WHERE to_regclass('wokker_vendor_reviews.order_observation_second_binding') IS NOT NULL
    OR to_regclass('wokker_vendor_reviews.order_observation_route') IS NOT NULL
 UNION ALL SELECT * FROM (VALUES
 ('wokker_vendor_reviews','order_observation_health_status',true,true,true,false),
 ('wokker_vendor_reviews','order_observation_health_incident',true,true,false,false)
 ) AS periodic_health_tables(schema_name,table_name,can_read,can_insert,can_update,can_delete)
 WHERE to_regclass('wokker_vendor_reviews.order_observation_health_status') IS NOT NULL
    OR to_regclass('wokker_vendor_reviews.order_observation_health_incident') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','order_observation_auto_receipt',true,true,false,false
 WHERE to_regclass('wokker_vendor_reviews.order_observation_auto_receipt') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','worker_control',true,false,false,false
 WHERE to_regclass('wokker_vendor_reviews.worker_control') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','order_observation_alert_claim',true,true,false,false
 WHERE to_regclass('wokker_vendor_reviews.order_observation_alert_claim') IS NOT NULL
 UNION ALL SELECT * FROM (VALUES
 ('wokker_vendor_reviews','order_observation_cutover_recovery',true,true,false,false),
 ('wokker_vendor_reviews','order_observation_cutover_claim',true,true,false,false)
 ) AS cutover_recovery_tables(schema_name,table_name,can_read,can_insert,can_update,can_delete)
 WHERE to_regclass('wokker_vendor_reviews.order_observation_cutover_recovery') IS NOT NULL
    OR to_regclass('wokker_vendor_reviews.order_observation_cutover_claim') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','order_observation_cutover_quarantine',true,true,false,false
 WHERE to_regclass('wokker_vendor_reviews.order_observation_cutover_quarantine') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','order_observation_deferred_comment',true,true,false,false
 WHERE to_regclass('wokker_vendor_reviews.order_observation_deferred_comment') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','order_observation_alert_quarantine',true,true,false,false
 WHERE to_regclass('wokker_vendor_reviews.order_observation_alert_quarantine') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','order_observation_attempt_hold',true,true,false,false
 WHERE to_regclass('wokker_vendor_reviews.order_observation_attempt_hold') IS NOT NULL
 UNION ALL SELECT 'wokker_yandex_ratings','schedule_worker_control',true,false,false,false
 WHERE to_regclass('wokker_yandex_ratings.schedule_worker_control') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','alert_worker_control',true,false,false,false
 WHERE to_regclass('wokker_vendor_reviews.alert_worker_control') IS NOT NULL
 UNION ALL SELECT 'wokker_vendor_reviews','order_observation_terminal_unknown',true,true,false,false
 WHERE to_regclass('wokker_vendor_reviews.order_observation_terminal_unknown') IS NOT NULL
 UNION ALL SELECT * FROM (VALUES
 ('wokker_vendor_reviews','order_observation_prior_day_approval',true,true,false,false),
 ('wokker_vendor_reviews','order_observation_prior_day_claim',true,true,false,false)
 ) AS prior_day_tables(schema_name,table_name,can_read,can_insert,can_update,can_delete)
 WHERE to_regclass('wokker_vendor_reviews.order_observation_prior_day_approval') IS NOT NULL
    OR to_regclass('wokker_vendor_reviews.order_observation_prior_day_claim') IS NOT NULL
 UNION ALL SELECT 'wokker_yandex_ratings','correction',true,true,false,false
 WHERE to_regclass('wokker_yandex_ratings.correction') IS NOT NULL
 UNION ALL SELECT 'wokker_yandex_ratings','proven_unsent_recovery',true,true,false,false
 WHERE to_regclass('wokker_yandex_ratings.proven_unsent_recovery') IS NOT NULL
), allowed_functions AS (
 SELECT to_regprocedure('wokker_yandex_acl.'||s) AS oid FROM unnest(%s::text[]) s
), wanted_schemas(name,owner_name) AS (VALUES
 ('wokker_vendor_reviews','wokker_yandex_storage'),('wokker_yandex_ratings','wokker_yandex_storage'),
 ('wokker_yandex_collector','wokker_yandex_storage'),('wokker_yandex_health','wokker_yandex_storage'),('wokker_yandex_acl','wokker_yandex_verifier')
)
SELECT r.rolname AS role,current_database() AS database,
 (current_user=session_user AND r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolbypassrls
 AND NOT r.rolcreaterole AND NOT r.rolcreatedb AND NOT r.rolreplication
 AND r.datdba<>r.oid AND NOT has_database_privilege(r.oid,r.database_oid,'CREATE')
 AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR (m.roleid=r.oid AND NOT (m.roleid=r.oid AND m.grantor=10 AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
      AND EXISTS(SELECT 1 FROM pg_roles creator WHERE creator.oid=m.member AND creator.rolname='postgres'
          AND creator.rolcreaterole AND creator.rolbypassrls AND NOT creator.rolsuper)
      AND EXISTS(SELECT 1 FROM pg_roles bootstrap WHERE bootstrap.oid=m.grantor AND bootstrap.rolsuper))))
 AND NOT EXISTS(SELECT 1 FROM pg_namespace n WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema'
   AND (n.nspowner=r.oid OR has_schema_privilege(r.oid,n.oid,'CREATE,USAGE WITH GRANT OPTION')))
 AND NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f','S')
   AND (c.relowner=r.oid OR (
    NOT EXISTS(SELECT 1 FROM expected e WHERE e.schema_name=n.nspname AND e.table_name=c.relname)
    AND NOT (n.nspname='wokker_yandex_collector' AND c.relname='audit_id_seq' AND c.relkind='S')
    -- The managed Supabase pg_stat_statements extension grants PUBLIC SELECT
    -- on exactly these views in an inaccessible schema. No effective access:
    -- require actual extension membership, prohibit schema USAGE/CREATE and
    -- every non-SELECT or grant-option privilege. Never exempt arbitrary ACLs.
    AND NOT (n.nspname='extensions' AND c.relkind='v'
      AND c.relname IN ('pg_stat_statements','pg_stat_statements_info')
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
   AND (p.proowner=r.oid OR (p.prosecdef AND p.oid NOT IN(SELECT oid FROM allowed_functions WHERE oid IS NOT NULL)
   AND has_schema_privilege(r.oid,n.oid,'USAGE') AND has_function_privilege(r.oid,p.oid,'EXECUTE'))))
 AND (SELECT count(*) FROM wanted_schemas s JOIN pg_namespace n ON n.nspname=s.name
   JOIN pg_roles o ON o.oid=n.nspowner WHERE o.rolname=s.owner_name AND NOT o.rolcanlogin
   AND NOT o.rolsuper AND NOT o.rolbypassrls AND NOT o.rolcreaterole AND NOT o.rolcreatedb AND NOT o.rolreplication
   AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=o.oid OR (m.roleid=o.oid AND NOT (m.roleid=o.oid AND m.grantor=10 AND m.admin_option AND NOT m.set_option AND NOT m.inherit_option
      AND EXISTS(SELECT 1 FROM pg_roles creator WHERE creator.oid=m.member AND creator.rolname='postgres'
          AND creator.rolcreaterole AND creator.rolbypassrls AND NOT creator.rolsuper)
      AND EXISTS(SELECT 1 FROM pg_roles bootstrap WHERE bootstrap.oid=m.grantor AND bootstrap.rolsuper))))
   AND has_schema_privilege(r.oid,n.oid,'USAGE')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) x WHERE x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_roles api WHERE api.rolname IN('anon','authenticated','service_role','authenticator')
          AND has_schema_privilege(api.oid,n.oid,'USAGE')))=5
 AND (SELECT count(*) FROM expected e JOIN pg_namespace n ON n.nspname=e.schema_name
   JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=e.table_name
   WHERE c.relkind IN ('r','p') AND c.relowner=n.nspowner
   AND c.relrowsecurity AND c.relforcerowsecurity AND row_security_active(c.oid)
   AND has_table_privilege(r.oid,c.oid,'SELECT')=e.can_read
   AND has_table_privilege(r.oid,c.oid,'INSERT')=e.can_insert
   AND has_table_privilege(r.oid,c.oid,'UPDATE')=e.can_update
   AND has_table_privilege(r.oid,c.oid,'DELETE')=e.can_delete
   AND NOT has_table_privilege(r.oid,c.oid,'TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION,DELETE WITH GRANT OPTION')
   AND NOT has_any_column_privilege(r.oid,c.oid,'REFERENCES,SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION')
   AND (e.can_read OR NOT has_any_column_privilege(r.oid,c.oid,'SELECT'))
   AND (e.can_insert OR NOT has_any_column_privilege(r.oid,c.oid,'INSERT'))
   AND (CASE WHEN e.schema_name='wokker_yandex_ratings' AND e.table_name IN ('correction','proven_unsent_recovery') THEN
      (SELECT count(*) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname IN ('state','receipt') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))=2
      AND NOT EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname NOT IN ('state','receipt') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))
      WHEN e.schema_name='wokker_vendor_reviews' AND e.table_name='order_observation_cutover_recovery' THEN
      (SELECT count(*) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname IN ('send_started_at','send_digest','send_snapshot_sha256','send_proof_sha256') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))=4
      AND NOT EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname NOT IN ('send_started_at','send_digest','send_snapshot_sha256','send_proof_sha256') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))
      WHEN (e.schema_name='wokker_vendor_reviews' AND e.table_name IN ('worker_control','alert_worker_control'))
         OR (e.schema_name='wokker_yandex_ratings' AND e.table_name='schedule_worker_control') THEN
      (SELECT count(*) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname IN ('last_result','last_attempt') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))=2
      AND NOT EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname NOT IN ('last_result','last_attempt') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))
      WHEN e.schema_name='wokker_vendor_reviews' AND e.table_name='order_observation_auto_receipt' THEN
      (SELECT count(*) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname IN ('state','acknowledged_at') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))=2
      AND NOT EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname NOT IN ('state','acknowledged_at') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))
      WHEN e.schema_name='wokker_vendor_reviews' AND e.table_name='order_observation_prior_day_claim' THEN
      (SELECT count(*) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname IN ('state','provider_receipt') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))=2
      AND NOT EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname NOT IN ('state','provider_receipt') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))
      WHEN e.schema_name='wokker_vendor_reviews' AND e.table_name='order_observation_health_incident' THEN
      (SELECT count(*) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname IN ('state','receipt','closed_at') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))=3
      AND NOT EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
          AND a.attname NOT IN ('state','receipt','closed_at') AND has_column_privilege(r.oid,c.oid,a.attnum,'UPDATE'))
      ELSE (e.can_update OR NOT has_any_column_privilege(r.oid,c.oid,'UPDATE')) END)
   AND (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid)=1
   AND EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='scoped_runtime'
     AND p.polcmd='*' AND p.polpermissive AND p.polroles=ARRAY[r.oid]
     AND pg_get_expr(p.polqual,p.polrelid)='true' AND pg_get_expr(p.polwithcheck,p.polrelid)='true')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) x WHERE x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_attribute a,LATERAL aclexplode(a.attacl) x WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped AND x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_roles api WHERE api.rolname IN('anon','authenticated','service_role','authenticator')
     AND (has_table_privilege(api.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR
          has_any_column_privilege(api.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))))=(SELECT count(*) FROM expected)
 AND EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='wokker_yandex_collector' AND c.relname='audit_id_seq' AND c.relkind='S'
   AND c.relowner=n.nspowner AND has_sequence_privilege(r.oid,c.oid,'USAGE')
   AND NOT has_sequence_privilege(r.oid,c.oid,'SELECT,UPDATE,USAGE WITH GRANT OPTION')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('s',c.relowner))) x WHERE x.grantee=0))
 AND (SELECT count(*) FROM allowed_functions a JOIN pg_proc p ON p.oid=a.oid
   JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE p.prosecdef AND p.proowner=n.nspowner AND p.proconfig=ARRAY['search_path=pg_catalog']
   AND has_function_privilege(r.oid,p.oid,'EXECUTE') AND NOT has_function_privilege(r.oid,p.oid,'EXECUTE WITH GRANT OPTION')
   AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) x WHERE x.grantee=0)
   AND NOT EXISTS(SELECT 1 FROM pg_roles api WHERE api.rolname IN('anon','authenticated','service_role','authenticator')
     AND has_function_privilege(api.oid,p.oid,'EXECUTE')))=5
 AND (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE n.nspname='wokker_yandex_acl')=5
 ) AS safe
FROM runtime r"""


def _attest(cur,config):
    cur.execute(_ATTEST,(_SIGNATURES,))
    row=cur.fetchone()
    if not row or row.get("safe") is not True or row.get("role")!=config.role or row.get("database")!=config.dbname:
        raise Unavailable()
    cur.execute("""SELECT p.proname,p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
                   WHERE n.nspname='wokker_yandex_acl'""")
    if not _guard_definitions_match({r["proname"]:r["prosrc"] for r in cur.fetchall()}):
        raise Unavailable("guard_definition")


@contextmanager
def get_conn(*,environ=None,opener=None,primary_factory=None):
    try:
        config=configuration(environ)
    except Unavailable as exc:
        if enabled(environ):
            _report_failure("configuration",exc)
        raise
    if not _slots.acquire(blocking=False):
        _report_failure("capacity")
        raise Unavailable()
    connection=None
    phase="primary_witness"
    try:
        # The primary transaction is kept/read-only solely to prove the actual
        # DB matches; neither core records nor any Yandex rows are accessed here.
        primary=primary_conn if primary_factory is None else primary_factory
        with primary() as db,db.cursor(cursor_factory=RealDictCursor) as origin:
            origin.execute("SET TRANSACTION READ ONLY")
            origin.execute("SET LOCAL statement_timeout='2s'")
            origin.execute("SET LOCAL lock_timeout='500ms'")
            lock=witness._primary_witness(origin,config,require_readonly=True)
            if lock is None:
                raise Unavailable()
            phase="connect"
            fn=psycopg2.connect if opener is None else opener
            custom=config.mode=="direct-custom"
            with (direct.pinned_ca(config.ca_file,config.ca_sha256) if custom else nullcontext(config.ca_file)) as rootcert:
                connection=fn(host=config.host,port=config.port,dbname=config.dbname,user=config.username,
                              password=config.password,sslmode="verify-full",sslrootcert=rootcert,
                              connect_timeout=3,application_name="wokker-yandex",options="",
                              **({"gssencmode":"disable"} if custom else {}))
            phase="dedicated_witness"
            connection.set_session(readonly=False,isolation_level="READ COMMITTED",autocommit=False)
            with connection:
                with connection.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute("SET LOCAL search_path=pg_catalog")
                    cur.execute("SET LOCAL statement_timeout='5s'")
                    cur.execute("SET LOCAL lock_timeout='500ms'")
                    if custom:
                        direct.require_backend_tls(cur,mapping=True)
                    if not witness._dedicated_witness(cur,lock):
                        raise Unavailable()
                    phase="role_attestation"
                    _attest(cur,config)
                phase="operation"
                yield connection
                phase="configuration_drift"
                latest=configuration(environ)
                if not hmac.compare_digest(latest.fingerprint(),config.fingerprint()):
                    raise Unavailable()
    except (psycopg2.Error,OSError,witness.DedicatedUnavailable) as exc:
        _report_failure(exc.phase if isinstance(exc,Unavailable) and exc.phase else phase,exc)
        raise Unavailable() from None
    finally:
        if connection is not None:
            try:connection.close()
            except Exception:pass
        _slots.release()
