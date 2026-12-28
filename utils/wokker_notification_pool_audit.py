"""Opt-in one-shot catalogue report; never a sender or a rollout gate."""
import asyncio
import json
import logging
import os
from pathlib import Path
from uuid import UUID

from utils.vendor_local_preflight import mark_once

ENABLE = "WOKKER_PUSH_POOL_AUDIT_ENABLED"
RUN_ID = "WOKKER_PUSH_POOL_AUDIT_RUN_ID"
MARKERS = Path("/data/wokker-push-pool-audit")
LOG = logging.getLogger(__name__)
# Fixed keys only; no environment dump, DSNs, token values, pilot identifiers.
FLAGS = (
    "WOKKER_WORK_PUSH_STAFF_DELIVERY", "WOKKER_FCM_WORK_SENDER_ENABLED",
    "WOKKER_FCM_DIRECT_KEY_ENABLED", "WOKKER_WORK_PUSH_ENABLED",
    "WOKKER_WORK_NOTIFICATION_STARTUP", "WOKKER_WORK_NOTIFICATION_SUPERVISOR",
    "WOKKER_WORK_NOTIFICATION_MANUAL_BATCH", "WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS",
    "WOKKER_WORK_NOTIFICATION_NEWS_POSITION_POLICY", "WOKKER_WORK_NOTIFICATION_RUNTIME_SCHEDULE",
    "WOKKER_NOTIFICATION_UNIFIED", "WOKKER_NOTIFICATION_OUTBOX_NEWS",
    "WOKKER_NOTIFICATION_OUTBOX_SCHEDULE", "WOKKER_NOTIFICATION_OUTBOX_ORDERS",
    "WOKKER_NOTIFICATION_OUTBOX_RELEASE", "WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS",
    "WOKKER_IOS_NEWS_ENROLLMENT", "WOKKER_IOS_NEWS_SENDER", "WOKKER_IOS_SCHEDULE_SENDER",
    "WOKKER_IOS_SCHEDULE_ENROLLMENT", "WOKKER_NOTIFICATION_SCHEDULE_ENQUEUE",
    "WOKKER_NOTIFICATION_SCHEDULE_CANCELLATIONS", "WOKKER_IOS_SCHEDULE_CANCELLATION_SENDER",
    "WOKKER_NOTIFICATION_V7_POINT_PROJECTION", "WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED",
)
# Identifiers are returned internally only for comparing the two paths. All
# other fields are fixed integers/booleans. No employee/device/event query.
QUERY = """
WITH required_rel(schema_name, relation_name) AS (VALUES
 ('public','wokker_notification_outbox'), ('public','wokker_notification_recipient_claims'),
 ('public','wokker_notification_deliveries'), ('public','wokker_native_push_devices'),
 ('wokker_push_runtime','news_settings'), ('wokker_push_policy','position_matrix'),
 ('wokker_push_policy','position_denials'), ('wokker_push_policy','news_rollout'),
 ('wokker_push_policy','news_position_resume'), ('wokker_push_schedule','settings'),
 ('wokker_ios_news','subscriptions'), ('wokker_ios_news_queue','activation'),
 ('wokker_ios_news_queue','publications'), ('wokker_ios_news_queue','current_publications'),
 ('wokker_ios_news_queue','attempts'), ('wokker_work','installation'),
 ('wokker_work','rollout'), ('wokker_work','targets'), ('wokker_work','schedule_subscriptions')
), rel AS (
 SELECT a.schema_name,a.relation_name,c.oid,c.relowner,c.relrowsecurity,c.relforcerowsecurity
 FROM required_rel a LEFT JOIN pg_catalog.pg_namespace n ON n.nspname=a.schema_name
 LEFT JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid AND c.relname=a.relation_name
 AND c.relkind IN ('r','p','v','m')
), required_col(schema_name,relation_name,column_name) AS (VALUES
 ('wokker_ios_news','subscriptions','consent_xid'), ('wokker_ios_news_queue','publications','capture_snapshot'),
 ('public','wokker_native_push_devices','binding'), ('wokker_ios_news','subscriptions','binding'),
 ('wokker_work','installation','v7_points'), ('wokker_work','installation','v7_android_version'),
 ('wokker_work','rollout','staff'), ('wokker_ios_news_queue','activation','staff')
), required_role(role_name) AS (VALUES
 ('wokker_push_news_definer'), ('wokker_push_schedule_definer'), ('wokker_push_news_sender'),
 ('wokker_push_schedule_sender'), ('wokker_push_ios_sender'), ('wokker_work_portal')
), role_rows AS (
 SELECT a.role_name,r.oid FROM required_role a LEFT JOIN pg_catalog.pg_roles r ON r.rolname=a.role_name
), ns AS (
 SELECT oid FROM pg_catalog.pg_namespace WHERE nspname IN
 ('wokker_push_runtime','wokker_push_policy','wokker_push_schedule','wokker_ios_news','wokker_ios_news_queue','wokker_work')
), required_fn(fn_name,args) AS (VALUES ('windows',''), ('android_open','bigint, bigint, text'),
 ('ios_open','uuid, text, text'), ('v7_android_open','bigint, bigint, text'), ('v7_ios_open','uuid, text')
), fn AS (
 SELECT p.oid,p.pronamespace FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 JOIN required_fn f ON f.fn_name=p.proname AND f.args=pg_catalog.oidvectortypes(p.proargtypes)
 WHERE n.nspname='wokker_work' AND p.prokind='f'
)
SELECT current_user::text AS role_name,session_user::text AS session_name,current_database() AS database_name,
 current_user=session_user AS direct_session,
 NOT me.rolsuper AS not_superuser,NOT me.rolbypassrls AS not_bypassrls,
 NOT me.rolcreaterole AS not_createrole,NOT me.rolcreatedb AS not_createdb,NOT me.rolreplication AS not_replication,
 (SELECT count(*)::int FROM rel WHERE oid IS NOT NULL) AS relations_present,
 (SELECT count(*)::int FROM role_rows WHERE oid IS NOT NULL) AS roles_present,
 (SELECT count(*)::int FROM required_col b JOIN rel r USING(schema_name,relation_name)
   JOIN pg_catalog.pg_attribute a ON a.attrelid=r.oid AND a.attname=b.column_name AND a.attnum>0 AND NOT a.attisdropped) AS columns_present,
 (SELECT count(*)::int FROM rel WHERE relrowsecurity) AS rls_enabled,
 (SELECT count(*)::int FROM rel WHERE relforcerowsecurity) AS rls_forced,
 (SELECT count(*)::int FROM rel WHERE oid IS NOT NULL AND pg_catalog.row_security_active(oid)) AS runtime_rls_active,
 (SELECT count(*)::int FROM rel WHERE relowner=me.oid) AS runtime_owned_relations,
 (SELECT count(*)::int FROM rel WHERE oid IS NOT NULL AND pg_catalog.has_any_column_privilege(oid,'SELECT')) AS runtime_readable_relations,
 (SELECT count(*)::int FROM rel WHERE oid IS NOT NULL AND pg_catalog.has_any_column_privilege(oid,'INSERT,UPDATE')) AS runtime_writable_relations,
 (SELECT count(*)::int FROM ns WHERE pg_catalog.has_schema_privilege(oid,'USAGE')) AS runtime_schema_usage,
 (SELECT count(*)::int FROM ns WHERE pg_catalog.has_schema_privilege(oid,'CREATE')) AS runtime_schema_create,
 COALESCE((SELECT pg_catalog.pg_has_role(oid,'USAGE') FROM role_rows WHERE role_name='wokker_work_portal'),false) AS portal_inherited,
 COALESCE((SELECT pg_catalog.pg_has_role(oid,'SET') FROM role_rows WHERE role_name='wokker_work_portal'),false) AS portal_settable,
 (SELECT count(*)::int FROM fn) AS portal_functions_present,
 (SELECT count(*)::int FROM fn WHERE pg_catalog.has_schema_privilege(pronamespace,'USAGE')
     AND pg_catalog.has_function_privilege(oid,'EXECUTE')) AS portal_functions_executable
FROM pg_catalog.pg_roles me WHERE me.rolname=current_user
"""
BOOL_FIELDS = ("direct_session", "not_superuser", "not_bypassrls", "not_createrole",
               "not_createdb", "not_replication", "portal_inherited", "portal_settable")
COUNT_FIELDS = ("relations_present", "roles_present", "columns_present", "rls_enabled",
                "rls_forced", "runtime_rls_active", "runtime_owned_relations",
                "runtime_readable_relations", "runtime_writable_relations", "runtime_schema_usage",
                "runtime_schema_create", "portal_functions_present", "portal_functions_executable")
IDENTITY = ("role_name", "session_name", "database_name")


def run_id(env=None):
    env = os.environ if env is None else env
    if env.get(ENABLE) != "1":
        return None
    raw = env.get(RUN_ID, "")
    try:
        return raw if str(UUID(raw)) == raw else None
    except (ValueError,TypeError,AttributeError):
        return None


def flag_report(env):
    def flag(k):
        val = env.get(k)
        return "unset" if val is None else "on" if val == "1" else "off" if val == "0" else "invalid"
    return {**{k:flag(k) for k in FLAGS},
            "staff_audience_selected":env.get("WOKKER_NOTIFICATION_AUDIENCE")=="staff",
            "android_v19_selected":env.get("WOKKER_NOTIFICATION_V7_ANDROID_VERSION")=="19",
            "pilot_restricted_configuration_present":any(k in env for k in
                ("WOKKER_ANDROID_NOTIFICATION_PILOT_USER_ID","WOKKER_IOS_NEWS_PILOT_LOGIN","WOKKER_WORK_PUSH_LOGINS"))}


def inspect_sync(connection=None):
    # This is the same pooled entry point used by work-notification HTTP routes.
    if connection is None:
        from db import get_conn
        connection = get_conn
    with connection() as conn:
        try:
            with conn.cursor() as c:
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                c.execute("SET LOCAL statement_timeout = '2s'")
                c.execute("SET LOCAL lock_timeout = '1s'")
                c.execute("SET LOCAL search_path = pg_catalog")
                c.execute(QUERY)
                row = c.fetchone()
                return dict(zip((d[0] for d in c.description),row,strict=True))
        finally:
            conn.rollback()


async def inspect_async(pool):
    async with pool.acquire(timeout=3) as conn, conn.transaction(isolation="repeatable_read",readonly=True):
        await conn.execute("SET LOCAL statement_timeout = '2s'", timeout=3)
        await conn.execute("SET LOCAL lock_timeout = '1s'", timeout=3)
        await conn.execute("SET LOCAL search_path = pg_catalog", timeout=3)
        return dict(await conn.fetchrow(QUERY, timeout=3))


def summarize(sync, asynchronous, env):
    def safe(r):
        if not all(type(r[k]) is bool for k in BOOL_FIELDS) or not all(
                type(r[k]) is int and r[k]>=0 for k in COUNT_FIELDS):
            raise ValueError("unexpected report shape")
        if not all(type(r[k]) is str and r[k] for k in IDENTITY):
            raise ValueError("unexpected identity shape")
        return {k:r[k] for k in (*BOOL_FIELDS,*COUNT_FIELDS)}
    s,a=safe(sync),safe(asynchronous)
    same=all(sync[k]==asynchronous[k] for k in IDENTITY)
    equality=same and s==a
    roles_safe=all(r[k] for r in (s,a) for k in
        ("direct_session","not_superuser","not_bypassrls","not_createrole","not_createdb","not_replication"))
    complete=all((r["relations_present"],r["roles_present"],r["columns_present"])==(19,6,8) for r in (s,a))
    portal=all(r["portal_inherited"] and r["portal_functions_present"]==5 and r["portal_functions_executable"]==5 for r in (s,a))
    status=("blocked_pool_identity" if not equality else "blocked_pool_role" if not roles_safe else
            "missing_catalogue" if not complete else "blocked_portal_rights" if not portal else "catalogue_present_review_required")
    return {"status":status,"identities_equal":same,"catalogues_equal":s==a,"roles_safe":roles_safe,
            "sync":s,"async":a,"flags":flag_report(env)}


async def run(pool):
    ident=run_id()
    if not ident:
        return
    try:
        if not mark_once(ident,MARKERS):
            LOG.info("WOKKER push pool audit: already attempted or invalid marker")
            return

        async def query():
            # Read-only, no worker/provider admission or claim/take calls.
            synchronous=await asyncio.to_thread(inspect_sync)
            asynchronous=await inspect_async(pool)
            return summarize(synchronous,asynchronous,os.environ)

        result=await asyncio.wait_for(query(),timeout=12)
        LOG.info("WOKKER push pool audit: run_id=%s %s",ident,json.dumps(result,sort_keys=True))
    except asyncio.CancelledError:
        raise
    except Exception:
        LOG.warning("WOKKER push pool audit: run_id=%s unavailable",ident)
