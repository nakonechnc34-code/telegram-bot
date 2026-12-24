"""One-time employee credentials never authenticate a normal session."""
import os
import secrets

from db import get_conn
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
    with get_conn() as db, db.cursor() as cur:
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
    with get_conn() as db, db.cursor() as cur:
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


_CAMPAIGN_QUERY = """SELECT 1 FROM wokker_employee_password_campaign_members m
                     JOIN users u ON u.user_id=m.user_id
                     WHERE m.user_id={param} AND m.completed_at IS NULL
                       AND NOT u.is_fired AND NOT u.is_super_admin"""


def campaign_pending_locked(cur, user_id):
    """Call while holding the same users row lock as session issuance."""
    if not campaign_enabled():
        return False
    cur.execute(_CAMPAIGN_QUERY.format(param="%s"), (user_id,))
    return cur.fetchone() is not None


async def campaign_pending_async_locked(conn, user_id):
    if not campaign_enabled():
        return False
    return await conn.fetchval(_CAMPAIGN_QUERY.format(param="$1"), user_id) is not None


def campaign_required(user):
    """Only call after authenticating the presented password."""
    if not campaign_enabled() or not user or user.get("is_fired") or user.get("is_super_admin"):
        return False
    with get_conn() as db, db.cursor() as cur:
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
    with get_conn() as db, db.cursor() as cur:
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
