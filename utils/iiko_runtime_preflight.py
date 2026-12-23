"""On-demand backend role preflight; advisory, not a migration or ACL signoff."""
from pathlib import Path
from threading import Lock
from time import monotonic

from psycopg2 import Error as DatabaseError

VERDICTS = frozenset({"restricted_candidate","privileged_or_shared","operator_review"})
_INTERVAL = 60.0
_lock = Lock()
_running = False
_not_before = 0.0
_SQL = Path(__file__).resolve().parents[1] / "ops/iiko_home_links/backend_role.sql"
# Distinct transaction advisory lock; across workers, no persisted state.
_LOCK_KEY = 764251547


class PreflightBusy(RuntimeError):
    def __init__(self):
        super().__init__("preflight busy")


class PreflightUnavailable(RuntimeError):
    def __init__(self):
        super().__init__("preflight unavailable")


def acquire():
    """Process-wide single flight; no per-user state and no database mutation."""
    global _running,_not_before
    with _lock:
        now=monotonic()
        if _running or now<_not_before:
            return False
        _running=True
        _not_before=now+_INTERVAL
        return True


def release():
    """Call in finally only after successful acquire()."""
    global _running
    with _lock:
        _running=False


# Source file contains role names/privileges for an operator's local use.
# This wrapper projects booleans only; no role name may leave SQL.
_ROLE_KEYS=("same_login","can_login","reserved_role","effective_superuser",
            "effective_bypass_rls","effective_create_role","effective_create_database",
            "effective_replication","has_direct_memberships","grants_runtime_to_other_roles",
            "current_database_create","current_database_owner","private_schema_exists",
            "private_table_exists","snapshot_grantable","public_create","public_grantable")
_REFERENCE_KEYS=("owns_existing_snapshot","existing_snapshot_select","existing_snapshot_insert")

_QUERY="""WITH backend AS (
{source}
)
SELECT b.same_login,r.rolcanlogin AS can_login,
   (r.rolname IN ('postgres','anon','authenticated','service_role','authenticator','supabase_admin',
                  'supabase_auth_admin','supabase_storage_admin') OR r.rolname LIKE 'pg_%') AS reserved_role,
   b.effective_superuser,b.effective_bypass_rls,b.effective_create_role,b.effective_create_database,
   b.effective_replication,b.has_direct_memberships,b.grants_runtime_to_other_roles,
   b.current_database_create,b.current_database_owner,b.private_schema_exists,b.private_table_exists,
   -- A grant option is authority to share; never include underlying ACL/role names.
   EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname='public' AND c.relname='wokker_schedule_snapshot'
          AND (has_table_privilege(r.oid,c.oid,
               'SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION,DELETE WITH GRANT OPTION,TRUNCATE WITH GRANT OPTION,REFERENCES WITH GRANT OPTION,TRIGGER WITH GRANT OPTION')
             OR has_any_column_privilege(r.oid,c.oid,
               'SELECT WITH GRANT OPTION,INSERT WITH GRANT OPTION,UPDATE WITH GRANT OPTION,REFERENCES WITH GRANT OPTION')))
      AS snapshot_grantable,
   has_schema_privilege(r.oid,'public','CREATE') AS public_create,
   has_schema_privilege(r.oid,'public','USAGE WITH GRANT OPTION,CREATE WITH GRANT OPTION') AS public_grantable,
   b.owns_existing_snapshot,b.existing_snapshot_select,b.existing_snapshot_insert
FROM backend b JOIN pg_roles r ON r.rolname=current_user
"""


def verdict(row):
    """Only coarse verdicts may be returned. Unknown is never a candidate."""
    if not isinstance(row,dict) or any(type(row.get(k)) is not bool for k in _ROLE_KEYS):
        return "operator_review"
    if (not row["same_login"] or not row["can_login"] or any(row[k] for k in (
        "reserved_role","effective_superuser","effective_bypass_rls","effective_create_role",
        "effective_create_database","effective_replication","has_direct_memberships",
        "grants_runtime_to_other_roles","current_database_create","current_database_owner",
        "snapshot_grantable","public_create","public_grantable"))):
        return "privileged_or_shared"
    if row["private_schema_exists"] or row["private_table_exists"]:
        return "operator_review"
    if any(type(row.get(k)) is not bool for k in _REFERENCE_KEYS):
        return "operator_review"
    if row["owns_existing_snapshot"]:
        return "privileged_or_shared"
    if not row["existing_snapshot_select"] or not row["existing_snapshot_insert"]:
        return "operator_review"
    return "restricted_candidate"


def inspect(cur):
    """Caller owns active READ ONLY transaction, timeout <= 2s and rollback.

    RealDictCursor. Only explicit authenticated route may call. Do not retry
    failures or return DB errors. The preflight lock ends with caller's txn.
    """
    try:
        # Never execute even the bounded metadata query in a writable or
        # unbounded transaction. Do not treat lock contention as a role result.
        cur.execute("""WITH limits AS (
              SELECT current_setting('transaction_read_only')='on' AND
                 current_setting('statement_timeout')::interval BETWEEN
                    interval '1 millisecond' AND interval '2 seconds' AS safe)
              SELECT safe, CASE WHEN safe THEN pg_try_advisory_xact_lock(%s::bigint)
                                ELSE false END AS acquired FROM limits""",(_LOCK_KEY,))
        limits=cur.fetchone()
        if not limits or limits.get("safe") is not True:
            raise PreflightUnavailable()
        if limits.get("acquired") is not True:
            raise PreflightBusy()
        sql=_SQL.read_text(encoding="utf-8").strip().rstrip(";")
        if not sql or len(sql)>65536:
            raise PreflightUnavailable()
        cur.execute(_QUERY.format(source=sql))
        row=cur.fetchone()
        if row is None:
            return "operator_review"
        if cur.fetchone() is not None:
            return "operator_review"
        return verdict(row)
    except (DatabaseError,OSError,UnicodeError,TypeError,AttributeError,ValueError,KeyError):
        raise PreflightUnavailable() from None
