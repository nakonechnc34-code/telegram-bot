"""One-time employee credentials never authenticate a normal session."""
import os
import secrets
from collections.abc import Mapping

from psycopg2 import OperationalError

from db import get_conn
from utils import employee_auth_pool
from utils.security import hash_password, verify_password

# Deliberately not a password hash. All existing login methods reject it.
PENDING_PASSWORD = "!wokker-employee-first-login-v1"


def enabled():
    return os.getenv("WOKKER_EMPLOYEE_FIRST_LOGIN") == "1"


def delegated_resets_enabled():
    return os.getenv("WOKKER_EMPLOYEE_DELEGATED_RESETS") == "1"


def issue():
    return secrets.token_urlsafe(18)


def eligible(user):
    return bool(user and not user.get("is_fired") and not user.get("is_super_admin")
                and user.get("password_hash") == PENDING_PASSWORD)


def revoke_password_sessions(cur, user_id):
    # These are the four independent Wokker login systems sharing users.password_hash.
    cur.execute("DELETE FROM web_sessions WHERE user_id=%s", (user_id,))
    cur.execute("DELETE FROM sales_sessions WHERE user_id=%s", (user_id,))
    cur.execute("DELETE FROM timesheet_sessions WHERE user_id=%s", (user_id,))
    cur.execute("DELETE FROM control_sessions WHERE user_id=%s", (user_id,))


def install(cur, user_id, login, temporary):
    cur.execute(
        """INSERT INTO wokker_employee_first_login(user_id, login, temporary_hash, expires_at)
           VALUES (%s,%s,%s,clock_timestamp()+interval '72 hours')""",
        (user_id, login, hash_password(temporary)),
    )


def _matching_hash(user, temporary):
    if not eligible(user) or not isinstance(temporary, str) or len(temporary) != 24:
        return None
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        cur.execute(
            """SELECT temporary_hash FROM wokker_employee_first_login
               WHERE user_id=%s AND login=%s AND expires_at>clock_timestamp()""",
            (user["user_id"], user["login"]),
        )
        row = cur.fetchone()
    return row[0] if row is not None and verify_password(temporary, row[0]) else None


def matches(user, temporary):
    return _matching_hash(user, temporary) is not None


def activate(user, temporary, permanent):
    matched_hash = _matching_hash(user, temporary)
    if matched_hash is None:
        return False
    password_hash = hash_password(permanent)
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        # Keep the same lock order as credential resets and native session issuance.
        cur.execute("SELECT user_id FROM users WHERE user_id=%s FOR UPDATE", (user["user_id"],))
        if cur.fetchone() is None:
            return False
        # Compare the same ticket again under the account lock before consuming it.
        cur.execute(
            """UPDATE users SET password_hash=%s
               WHERE user_id=%s AND login=%s AND password_hash=%s
                 AND NOT is_fired AND NOT is_super_admin
                 AND EXISTS (
                   SELECT 1 FROM wokker_employee_first_login p WHERE p.user_id=users.user_id
                   AND p.login=users.login AND p.temporary_hash=%s AND p.expires_at>clock_timestamp()
                 ) RETURNING user_id""",
            (password_hash,user["user_id"],user["login"],PENDING_PASSWORD,matched_hash),
        )
        if cur.fetchone() is None:
            return False
        cur.execute("DELETE FROM wokker_employee_first_login WHERE user_id=%s", (user["user_id"],))
        complete_campaign_locked(cur, user["user_id"])
        revoke_password_sessions(cur, user["user_id"])
    return True

# Separate opt-in campaign for existing credentials. No password hashes in membership.
def campaign_enabled():
    return os.getenv("WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN") == "1"


# The installed campaign tables have ENABLE RLS and no policies. A role
# that sees a filtered table (even with SELECT granted) could otherwise
# mistake an enrolled account for an account outside the campaign. Do not
# infer "not enrolled" unless the runtime can read the entire table.
_CAMPAIGN_QUERY = """SELECT CASE WHEN u.is_fired OR u.is_super_admin THEN false
                       WHEN row_security_active('wokker_employee_password_campaign_members'::regclass)
                         THEN NULL
                       ELSE EXISTS (
                         SELECT 1 FROM wokker_employee_password_campaign_members m
                         WHERE m.user_id=u.user_id AND m.completed_at IS NULL
                       ) END AS pending
                     FROM users u WHERE u.user_id={param}"""


def _campaign_visibility_checked(value):
    # NULL means the current role may see only a subset of campaign members.
    # Fail closed for a pending check and for activation; no session or new
    # password may be issued based on an incomplete campaign query.
    if value is None:
        raise OperationalError("Password campaign membership visibility unavailable")
    return value is True


def campaign_pending_locked(cur, user_id):
    """Call while holding the same users row lock as session issuance."""
    if not campaign_enabled():
        return False
    cur.execute(_CAMPAIGN_QUERY.format(param="%s"), (user_id,))
    row = cur.fetchone()
    # Portal and native session issuers use RealDictCursor, other callers use tuples.
    if isinstance(row, Mapping):
        return _campaign_visibility_checked(row["pending"])
    return _campaign_visibility_checked(row[0] if row is not None else None)


async def campaign_pending_async_locked(conn, user_id):
    if not campaign_enabled():
        return False
    result = await conn.fetchval(_CAMPAIGN_QUERY.format(param="$1"), user_id)
    return _campaign_visibility_checked(result)


def campaign_required(user):
    """Only call after authenticating the presented password."""
    if not campaign_enabled() or not user or user.get("is_fired") or user.get("is_super_admin"):
        return False
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        return campaign_pending_locked(cur, user["user_id"])


def complete_campaign_locked(cur, user_id):
    if campaign_enabled():
        cur.execute("""UPDATE wokker_employee_password_campaign_members
                       SET completed_at=clock_timestamp()
                       WHERE user_id=%s AND completed_at IS NULL""", (user_id,))


def activate_campaign(user, current, permanent):
    if not campaign_enabled() or not user or user.get("is_fired") or user.get("is_super_admin"):
        return False
    stored = user.get("password_hash")
    if not stored or not verify_password(current, stored):
        return False
    password_hash = hash_password(permanent)
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        cur.execute("""SELECT 1 FROM users WHERE user_id=%s AND login=%s AND password_hash=%s
                       AND NOT is_fired AND NOT is_super_admin FOR UPDATE""",
                    (user["user_id"], user["login"], stored))
        if cur.fetchone() is None or not campaign_pending_locked(cur, user["user_id"]):
            return False
        cur.execute("UPDATE users SET password_hash=%s WHERE user_id=%s",
                    (password_hash, user["user_id"]))
        complete_campaign_locked(cur, user["user_id"])
        revoke_password_sessions(cur, user["user_id"])
    return True
