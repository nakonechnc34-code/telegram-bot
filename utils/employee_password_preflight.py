"""Opt-in, one-shot employee password campaign audit via the app's actual pool."""
import asyncio
import json
import logging
import os
from pathlib import Path
from uuid import UUID

from utils.vendor_local_preflight import mark_once

LOG = logging.getLogger(__name__)
ENABLE = "WOKKER_EMPLOYEE_PREFLIGHT_ENABLED"
RUN_ID = "WOKKER_EMPLOYEE_PREFLIGHT_RUN_ID"
MARKERS = Path("/data/wokker-employee-preflight")
SQL_PATH = Path(__file__).resolve().parents[1] / "ops/employee_password_campaign/preflight_four_tables.sql"


def run_id(env=None):
    if env is None:
        env = os.environ
    if env.get(ENABLE) != "1":
        return None
    raw = env.get(RUN_ID, "")
    try:
        return raw if str(UUID(raw)) == raw else None
    except (ValueError, TypeError, AttributeError):
        return None


def statements():
    # Fixed version-controlled operator report, no external SQL inputs. Reject
    # shape drift rather than interpreting a newly added statement at startup.
    parts = [p.strip() for p in "\n".join(
        line for line in SQL_PATH.read_text().splitlines()
        if not line.lstrip().startswith("--")).split(";") if p.strip()]
    if (len(parts) != 12 or
            parts[0] != "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" or
            parts[1] != "SET LOCAL statement_timeout = '2s'" or
            parts[2] != "SET LOCAL lock_timeout = '1s'" or
            parts[6] != "SET LOCAL row_security = off" or
            parts[-1] != "ROLLBACK" or
            not all(parts[i].startswith("SELECT ") for i in (3, 4, 5, 7, 8, 9, 10))):
        raise ValueError("unexpected operator report")
    return parts


def dependency_blocker(rows):
    required = {"users", "web_sessions", "sales_sessions", "timesheet_sessions", "control_sessions", "admin_audit"}
    if len(rows) != 6 or {row["name"] for row in rows} != required:
        return "unavailable"
    if any(row["name"] == "users" and row["runtime_row_security_active"] is not False for row in rows):
        return "blocked_user_visibility"
    if not all(
        all(row[key] is True for key in ("installed", "in_runtime_schema", "may_select_user_id",
             "may_read_account", "may_update_password", "may_insert_required", "may_revoke_required"))
        and row["runtime_row_security_active"] is False
        for row in rows
    ):
        return "blocked_dependency_security"
    return None


async def inspect_connection(conn):
    parts = statements()
    # Read-only on actual runtime role; never output schema/role names.
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        await conn.execute(parts[1])
        await conn.execute(parts[2])
        role = await conn.fetchrow(parts[3], timeout=3)
        if role is None or role["not_superuser"] is not True or role["not_bypassrls"] is not True:
            return {"status": "blocked_role"}
        rows = await conn.fetch(parts[4], timeout=3)
        specs = {"wokker_employee_first_login", "wokker_employee_password_campaign",
                 "wokker_employee_password_campaign_members", "wokker_employee_browser_challenge"}
        if len(rows) != 4 or {row["name"] for row in rows} != specs:
            return {"status": "unavailable"}
        if not all(row["installed"] is True for row in rows):
            installed = sum(row["installed"] is True for row in rows)
            # Even before creating tables, prove the schema permissions and the
            # six existing stores on the same connection. No account data read.
            dependencies = await conn.fetch(parts[5], timeout=3)
            return {"status": "missing_schema", "installed": installed,
                    "fresh_install_schema_ready": installed == 0 and role["fresh_install_schema_ready"] is True,
                    "existing_dependencies_ready": dependency_blocker(dependencies) is None}
        if not all(
            all(row[key] is True for key in ("in_runtime_schema", "regular_table", "runtime_owns_table", "row_security",
                 "may_select", "may_insert", "may_update", "may_delete"))
            and row["forced_row_security"] is False
            and row["runtime_row_security_active"] is False
            and all(row[key] == 0 for key in ("public_acl_entries", "non_owner_acl_entries",
                     "policies", "data_api_roles_with_privileges",
                     "non_owner_column_acl_entries", "owned_sequences", "data_api_owner_memberships",
                     "data_api_roles_with_column_privileges", "data_api_roles_with_maintain"))
            for row in rows
        ):
            return {"status": "blocked_table_security"}
        dependencies = await conn.fetch(parts[5], timeout=3)
        blocker = dependency_blocker(dependencies)
        if blocker is not None:
            return {"status": blocker}
        await conn.execute(parts[6], timeout=3)
        eligible = await conn.fetchrow(parts[7], timeout=3)
        members = await conn.fetchrow(parts[8], timeout=3)
        unenrolled = await conn.fetchrow(parts[9], timeout=3)
        invitations = await conn.fetchrow(parts[10], timeout=3)
        report = {"eligible": eligible["eligible"],
                  "excluded_superadmins": eligible["excluded_superadmins"],
                  "unknown_account_flags": eligible["unknown_account_flags"],
                  "invalid_eligible_logins": eligible["invalid_eligible_logins"],
                  "eligible_login_collision_groups": eligible["eligible_login_collision_groups"],
                  "already_started": members["already_started"],
                  "enrolled": members["enrolled"], "pending": members["pending"],
                  "completed": members["completed"], "enrolled_superadmins": members["enrolled_superadmins"],
                  "enrolled_fired": members["enrolled_fired"],
                  "unknown_member_status": members["unknown_member_status"],
                  "eligible_not_enrolled": unenrolled["eligible_not_enrolled"],
                  "open_individual_first_logins": invitations["open_individual_first_logins"],
                  "challenge_rows": invitations["challenge_rows"], "live_challenges": invitations["live_challenges"]}
        ready = (not report["already_started"] and
                 all(report[k] == 0 for k in ("unknown_account_flags", "invalid_eligible_logins",
                         "eligible_login_collision_groups", "enrolled", "pending", "completed",
                         "enrolled_superadmins", "enrolled_fired", "unknown_member_status",
                         "open_individual_first_logins", "challenge_rows", "live_challenges")) and
                 report["eligible"] == report["eligible_not_enrolled"])
        return {"status": "database_preflight_ready" if ready else "blocked_cohort", **report}


async def run(pool):
    ident = run_id()
    if not ident:
        return
    try:
        if not mark_once(ident, MARKERS):
            LOG.info("Employee password preflight: already_attempted_or_invalid_marker")
            return

        async def query():
            async with pool.acquire(timeout=3) as conn:
                return await inspect_connection(conn)

        result = await asyncio.wait_for(query(), timeout=12)
        # Fixed report keys and values only. Never log DSN, role name, IDs,
        # SQL error detail, password or member rows.
        LOG.info("Employee password preflight: run_id=%s %s", ident, json.dumps(result, sort_keys=True))
    except asyncio.CancelledError:
        raise
    except Exception:
        LOG.warning("Employee password preflight: run_id=%s unavailable", ident)
