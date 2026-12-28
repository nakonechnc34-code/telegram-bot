"""Read-only Sales admission evidence; never a source call, permit or activation.

The explicit caller supplies a trusted, active READ ONLY repeatable-read
transaction on the actual proposed runtime role. This module has no connection
factory, environment/credential read, startup hook, scheduler or HTTP import.
"""
from datetime import date
import re
from uuid import UUID

from utils.sales_restaurant_status import active_sql


_BASE = {
    "restaurants": ("key", "name", "force_status"),
    "restaurant_integrations": ("restaurant_key", "iiko_name", "iiko_code"),
    "sales_iiko_verified": ("restaurant_key", "mapping_sha256", "reference_day", "verified_at"),
    "sales_iiko_snapshots": ("restaurant_key", "sale_date", "fingerprint", "observed_at"),
    "sales_iiko_schedule": ("state", "next_attempt"),
    "wokker_iiko_account_hold": ("scope", "not_before"),
}
_GUARD = {
    "wokker_sales_iiko_read_scope": ("scope", "pace_policy_sha", "pace_next_start_after"),
    "wokker_sales_iiko_read_permit": ("scope", "state", "kind", "pace_policy_sha"),
}
_TABLES = _BASE | _GUARD
_SHA = re.compile(r"[0-9a-f]{64}")
_POINT = re.compile(r"[a-z0-9_][a-z0-9_-]{0,63}")
_ROLE = re.compile(r"[A-Za-z0-9_.-]{1,63}")


def _report(status, **facts):
    # No identifiers, role names, dates, source labels, digests, PII or
    # credentials in report; even a completely quiet snapshot is not a grant.
    return dict(status=status, live_source_verified=False,
                exclusive_owner_verified=False, allowed=False, **facts)


def _one(cur, sql, args=()):
    cur.execute(sql, args)
    row = cur.fetchone()
    if type(row) is not dict and not isinstance(row, dict):
        raise ValueError("unavailable")
    if cur.fetchone() is not None:
        raise ValueError("unavailable")
    return row


def _valid_uuid(value):
    try:
        return type(value) is str and str(UUID(value)) == value and UUID(value).int != 0
    except (ValueError, TypeError, AttributeError):
        return False


_SAFE_SQL = """
SELECT pg_catalog.current_setting('transaction_read_only')='on'
    AND pg_catalog.current_setting('transaction_isolation')='repeatable read'
    AND pg_catalog.current_setting('statement_timeout')::interval BETWEEN interval '1 ms' AND interval '2 seconds'
    AND pg_catalog.current_setting('lock_timeout')::interval BETWEEN interval '1 ms' AND interval '1 second'
    AS bounded,
    (pg_catalog.current_schemas(true)=ARRAY['pg_catalog','public']::name[]
       AND pg_catalog.pg_my_temp_schema()=0) AS exact_search_path,
    %s::date < (pg_catalog.transaction_timestamp() AT TIME ZONE 'Europe/Moscow')::date AS closed_day
"""

_ROLE_SQL = """
SELECT     (current_user=session_user AND current_user=%s AND pg_catalog.current_database()=%s
      AND r.rolcanlogin AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication)
      AND r.rolname NOT IN ('postgres','anon','authenticated','service_role','authenticator','supabase_admin',
                            'supabase_auth_admin','supabase_storage_admin')
      AND r.rolname NOT LIKE 'pg_%%'
      AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members m
                      WHERE m.member=r.oid OR m.roleid=r.oid)
      AND NOT pg_catalog.has_database_privilege(r.oid,pg_catalog.current_database(),'CREATE')
      AND NOT EXISTS(SELECT 1 FROM pg_catalog.pg_database d
                     WHERE d.datname=pg_catalog.current_database() AND d.datdba=r.oid)
      AND NOT pg_catalog.has_schema_privilege(r.oid,'public','CREATE')
      AND NOT pg_catalog.has_schema_privilege(r.oid,'public','USAGE WITH GRANT OPTION,CREATE WITH GRANT OPTION'))
      AS restricted_role_candidate
FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
"""

# The catalog query does not read any table contents. All names are internal
# constants; only exact schema/name matches may qualify. No search-path alias.
_REL_SQL = """
SELECT n.nspname='public' AND c.relkind='r'
       AND pg_catalog.to_regclass(%s)=c.oid AS exact_relation,
       c.relrowsecurity AS row_security,
       pg_catalog.has_table_privilege(c.oid,'UPDATE') AS table_update,
       pg_catalog.has_table_privilege(c.oid,'INSERT') AS table_insert,
       pg_catalog.row_security_active(c.oid) AS row_security_active,
       c.relowner=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user) AS runtime_owns,
       pg_catalog.has_table_privilege(c.oid,
           'SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION,DELETE WITH GRANT OPTION,TRUNCATE WITH GRANT OPTION,REFERENCES WITH GRANT OPTION,TRIGGER WITH GRANT OPTION')
          OR pg_catalog.has_any_column_privilege(c.oid,
           'SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION,REFERENCES WITH GRANT OPTION')
          AS grantable,
       (pg_catalog.has_table_privilege(c.oid,%s)
          OR pg_catalog.has_any_column_privilege(c.oid,%s)
          OR CASE WHEN pg_catalog.current_setting('server_version_num')::integer>=170000
             THEN pg_catalog.has_table_privilege(c.oid,'MAINTAIN,MAINTAIN WITH GRANT OPTION')
             ELSE false END) AS excessive_write,
       NOT EXISTS (
          SELECT 1 FROM unnest(%s::text[]) required(col)
          WHERE NOT EXISTS(SELECT 1 FROM pg_catalog.pg_attribute a
             WHERE a.attrelid=c.oid AND a.attname=required.col AND a.attnum>0 AND NOT a.attisdropped
               AND pg_catalog.has_column_privilege(c.oid,a.attnum,'SELECT'))
       ) AS readable_columns
FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname=%s
"""

# Match exactly the supported stored snapshot encoding in iiko_sales_worker._store_snapshot:
# revenue alone, revenue:metrics, revenue:metrics:channels, or confirmed-empty:revenue:metrics.
# Format/observation metadata never proves source completeness, freshness, ownership or admission.
_SOURCE_SQL = f"""
SELECT EXISTS(SELECT 1 FROM public.restaurants r
  JOIN public.restaurant_integrations i ON i.restaurant_key=r.key
  WHERE r.key=%s AND {active_sql("r.force_status")}
    AND lower(btrim(r.key))<>'office' AND lower(btrim(r.name))<>'офис'
    AND btrim(i.iiko_name)<>'' AND btrim(i.iiko_code)<>'') AS active_mapped_point,
 EXISTS(SELECT 1 FROM public.sales_iiko_verified v WHERE v.restaurant_key=%s
   AND v.mapping_sha256=%s AND v.verified_at<=pg_catalog.transaction_timestamp()) AS stored_mapping_matches,
 EXISTS(SELECT 1 FROM public.sales_iiko_verified v WHERE v.restaurant_key=%s
   AND v.mapping_sha256=%s AND v.reference_day=%s AND v.verified_at<=pg_catalog.transaction_timestamp())
   AS requested_day_reference_exists,
 EXISTS(SELECT 1 FROM public.sales_iiko_snapshots s WHERE s.restaurant_key=%s
   AND s.sale_date=%s AND s.fingerprint~
       '^([0-9a-f]{{64}}(:[0-9a-f]{{64}}){{0,2}}|confirmed-empty:[0-9a-f]{{64}}:[0-9a-f]{{64}})$'
   AND s.observed_at<=pg_catalog.transaction_timestamp()) AS stored_snapshot_observed
"""

_COORD_SQL = """
SELECT EXISTS(SELECT 1 FROM public.wokker_iiko_account_hold WHERE scope=%s) AS account_scope_present,
 EXISTS(SELECT 1 FROM public.wokker_iiko_account_hold WHERE scope=%s
         AND not_before>pg_catalog.transaction_timestamp()) AS account_paused,
 EXISTS(SELECT 1 FROM public.sales_iiko_schedule WHERE state='running') AS running_visible,
 EXISTS(SELECT 1 FROM public.sales_iiko_schedule WHERE state='rate_limited'
         AND next_attempt>pg_catalog.transaction_timestamp()) AS schedule_paused
"""

_GUARD_SQL = """
SELECT EXISTS(SELECT 1 FROM public.wokker_sales_iiko_read_scope WHERE scope=%s
         AND pace_policy_sha=%s) AS visible_scope_matches,
 EXISTS(SELECT 1 FROM public.wokker_sales_iiko_read_scope WHERE scope=%s
         AND pace_next_start_after>pg_catalog.transaction_timestamp()) AS visible_pacing_pause,
 EXISTS(SELECT 1 FROM public.wokker_sales_iiko_read_permit WHERE scope=%s AND state='active') AS visible_active,
 EXISTS(SELECT 1 FROM public.wokker_sales_iiko_read_permit WHERE scope=%s AND state='uncertain') AS visible_uncertain,
 EXISTS(SELECT 1 FROM public.wokker_sales_iiko_read_permit WHERE scope=%s
         AND state IN ('active','uncertain') AND pace_policy_sha IS DISTINCT FROM %s) AS visible_mismatched_policy
"""


def inspect(cur, *, expected_role, expected_database, point, day, mapping_sha, scope, pace_policy_sha):
    """Bounded diagnostic on caller's transaction; caller must always rollback.

    No lock/claim/write, no external lookup, no retry. A missing row under
    RLS is not proof of absence. Positive local metadata is not actual source
    proof; another process may start instantly after a repeatable-read snapshot.
    The role check is a narrow catalogue candidate, not full runtime ACL signoff.
    """
    if (type(expected_role) is not str or not _ROLE.fullmatch(expected_role)
        or type(expected_database) is not str or not _ROLE.fullmatch(expected_database)
        or type(point) is not str or not _POINT.fullmatch(point)
        or type(day) is not date or type(mapping_sha) is not str or not _SHA.fullmatch(mapping_sha)
        or not _valid_uuid(scope) or type(pace_policy_sha) is not str or not _SHA.fullmatch(pace_policy_sha)):
        return _report("invalid_scope")
    try:
        safe = _one(cur, _SAFE_SQL, (day,))
        if safe.get("bounded") is not True:
            return _report("unsafe_transaction")
        if safe.get("closed_day") is not True:
            return _report("not_closed_day")
        if safe.get("exact_search_path") is not True:
            return _report("blocked_role_or_path")
        role = _one(cur, _ROLE_SQL, (expected_role, expected_database))
        if role.get("restricted_role_candidate") is not True:
            return _report("blocked_role_or_path")
        catalog = {}
        for name, columns in _TABLES.items():
            # A proposed dedicated preview role may mutate only the guard
            # scope/permit and existing account hold, not source/schedule data.
            # Actual minimum write grants are still unverified and never used.
            writes = ("DELETE,TRUNCATE,REFERENCES,TRIGGER" if name in _GUARD or name=="wokker_iiko_account_hold"
                      else "INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER")
            column_writes = ("REFERENCES" if name in _GUARD or name=="wokker_iiko_account_hold"
                             else "INSERT,UPDATE,REFERENCES")
            if name in ("wokker_iiko_account_hold","wokker_sales_iiko_read_scope"):
                writes += ",INSERT"
                column_writes += ",INSERT"
            cur.execute(_REL_SQL, (name, writes, column_writes, list(columns), name))
            row = cur.fetchone()
            if row is not None and cur.fetchone() is not None:
                return _report("catalogue_unavailable")
            catalog[name] = row
        present = sum(row is not None for row in catalog.values())
        facts = dict(relations_present=present, relations_expected=len(_TABLES),
                     restricted_role_candidate=True)
        for name, row in catalog.items():
            if row is None:
                continue
            if (row.get("exact_relation") is not True or row.get("runtime_owns") is not False
                or row.get("grantable") is not False or row.get("excessive_write") is not False
                or row.get("readable_columns") is not True
                or type(row.get("row_security_active")) is not bool
                or name in _GUARD and row.get("row_security") is not True):
                return _report("blocked_catalogue", **facts)
        if any(catalog[name] is None for name in _BASE):
            return _report("missing_dependency", **facts)
        # Existing source and legacy scheduling rows must be completely visible;
        # reading merely visible subsets could falsely report no old worker.
        if any(catalog[name]["row_security_active"] for name in _BASE):
            return _report("dependency_visibility_unverified", **facts)
        source = _one(cur, _SOURCE_SQL, (point,point,mapping_sha,point,mapping_sha,day,point,day))
        coord = _one(cur, _COORD_SQL, (scope,scope))
        if any(type(value) is not bool for value in (*source.values(), *coord.values())):
            return _report("catalogue_unavailable", **facts)
        facts.update(source); facts.update(coord)
        if not source["active_mapped_point"] or not source["stored_mapping_matches"]:
            return _report("stored_mapping_unverified", **facts)
        if not coord["account_scope_present"]:
            return _report("scope_unprovisioned", **facts)
        if coord["account_paused"] or coord["schedule_paused"] or coord["running_visible"]:
            return _report("legacy_busy_or_paused", **facts)
        if any(catalog[name] is None for name in _GUARD):
            return _report("missing_guard_schema", **facts)
        # Even with an RLS-filtered role, positive busy evidence can block.
        # Negative evidence is explicitly visible-only and never grants.
        guard = _one(cur, _GUARD_SQL, (scope,pace_policy_sha,scope,scope,scope,scope,pace_policy_sha))
        if any(type(value) is not bool for value in guard.values()):
            return _report("catalogue_unavailable", **facts)
        facts.update(guard)
        facts["guard_rls_active"] = any(catalog[name]["row_security_active"] for name in _GUARD)
        facts["guard_write_grants_candidate"] = all(catalog[name].get("table_update") is True for name in (*_GUARD,"wokker_iiko_account_hold")) and catalog["wokker_sales_iiko_read_permit"].get("table_insert") is True
        if any(guard[k] for k in ("visible_pacing_pause","visible_active","visible_uncertain","visible_mismatched_policy")):
            return _report("guard_busy_or_paused", **facts)
        if not guard["visible_scope_matches"]:
            return _report("guard_scope_unverified", **facts)
        if facts["guard_rls_active"]:
            return _report("guard_visibility_unverified", **facts)
        return _report("external_evidence_required", **facts)
    except Exception:
        # Bounded result only, never raw SQL, DSN, role, source data or errors.
        return _report("unavailable")
