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
SQL_PATH = Path(__file__).resolve().parents[1] / "ops/employee_password_campaign/preflight.sql"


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
    if (len(parts) != 11 or
            parts[0] != "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" or
            parts[1] != "SET LOCAL statement_timeout = '2s'" or
            parts[4] != "SET LOCAL row_security = off" or
            parts[-1] != "ROLLBACK" or
            not all(parts[i].startswith("SELECT ") for i in (2, 3, 5, 6, 7, 8, 9))):
        raise ValueError("unexpected operator report")
    return parts


async def inspect_connection(conn):
    parts = statements()
    # asyncpg's transaction context guarantees rollback even on cancellation;
    # begin and rollback delimiters in the report are represented here.
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        await conn.execute(parts[1])
        await conn.execute("SET LOCAL lock_timeout = '1s'")
        role = await conn.fetchrow(parts[2], timeout=3)
        if role is None or role["is_superuser"] is not False or role["bypasses_rls"] is not False:
            return {"status": "blocked_role"}
        rows = await conn.fetch(parts[3], timeout=3)
        specs = {"wokker_employee_first_login", "wokker_employee_password_campaign",
                 "wokker_employee_password_campaign_members"}
        if len(rows) != 3 or {row["name"] for row in rows} != specs:
            return {"status": "unavailable"}
        if not all(row["installed"] is True for row in rows):
            return {"status": "missing_schema", "installed": sum(row["installed"] is True for row in rows)}
        if not all(tuple(row)[1:] == (True, True, True, False, False, True, 0,
                                     True, True, True, True) for row in rows):
            return {"status": "blocked_table_security"}
        await conn.execute(parts[4], timeout=3)
        users = await conn.fetchrow(parts[5], timeout=3)
        if tuple(users) != (False, True):
            return {"status": "blocked_user_visibility"}
        eligible = await conn.fetchrow(parts[6], timeout=3)
        members = await conn.fetchrow(parts[7], timeout=3)
        unenrolled = await conn.fetchrow(parts[8], timeout=3)
        open_logins = await conn.fetchrow(parts[9], timeout=3)
        report = {"eligible": eligible["eligible"],
                  "excluded_superadmins": eligible["excluded_superadmins"],
                  "unknown_account_flags": eligible["unknown_account_flags"],
                  "already_started": members["already_started"],
                  "enrolled": members["enrolled"], "pending": members["pending"],
                  "completed": members["completed"],
                  "enrolled_superadmins": members["enrolled_superadmins"],
                  "enrolled_fired": members["enrolled_fired"],
                  "unknown_member_status": members["unknown_member_status"],
                  "eligible_not_enrolled": unenrolled["eligible_not_enrolled"],
                  "open_individual_first_logins": open_logins["open_individual_first_logins"]}
        ready = (not report["already_started"] and
                 all(report[k] == 0 for k in ("unknown_account_flags", "enrolled", "pending",
                         "completed", "enrolled_superadmins", "enrolled_fired",
                         "unknown_member_status", "open_individual_first_logins")) and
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
