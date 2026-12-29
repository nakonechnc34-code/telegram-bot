"""One-time desktop password-change capability, never a portal session."""
import hashlib
import hmac
import json
import os
import re
import secrets

from psycopg2 import OperationalError
from db import get_conn
from utils import employee_first_login as first
from utils import employee_auth_pool
from utils.security import hash_password, verify_password

TTL = 300
COOKIE = "__Host-wokker_password_change"
_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")


def enabled():
    return os.getenv("WOKKER_EMPLOYEE_BROWSER_CHALLENGE") == "1" and (
        first.enabled() or first.campaign_enabled()
    )


def token_digest(cookie, secret):
    if secret is None or not isinstance(cookie, str) or not _TOKEN_RE.fullmatch(cookie):
        return None
    return hmac.new(secret, b"wokker-password-change-token-v1\x00" + cookie.encode("ascii"), hashlib.sha256).hexdigest()


def _visible(cur, relation):
    cur.execute("SELECT row_security_active(%s::regclass)", (relation,))
    if cur.fetchone()[0]:
        raise OperationalError("Password change capability visibility unavailable")


def _locked_state(cur, uid, secret):
    # All credential changes/session issuance take users row lock first.
    cur.execute("""SELECT login,password_hash,is_fired,is_super_admin,position
                   FROM users WHERE user_id=%s FOR UPDATE""", (uid,))
    account = cur.fetchone()
    if not account:
        return None
    login, stored, fired, super_admin, position = account
    if fired or super_admin or not stored or (position or "").strip().casefold() == "тайный гость":
        return None
    campaign = None
    if first.campaign_enabled():
        if first.campaign_pending_locked(cur, uid):
            _visible(cur, "wokker_employee_password_campaign")
            cur.execute("SELECT started_at FROM wokker_employee_password_campaign WHERE singleton")
            row = cur.fetchone()
            if not row:
                raise OperationalError("Password campaign identity unavailable")
            campaign = row[0].isoformat()
    temporary = stored == first.PENDING_PASSWORD
    valid_until = None
    current = stored
    if temporary:
        if not first.enabled():
            return None
        _visible(cur, "wokker_employee_first_login")
        cur.execute("""SELECT temporary_hash, expires_at FROM wokker_employee_first_login
                       WHERE user_id=%s AND login=%s AND expires_at>clock_timestamp()""", (uid, login))
        row = cur.fetchone()
        if not row:
            return None
        current, expires = row
        valid_until = expires
    elif campaign is None:
        return None
    identity = json.dumps([uid,login,stored,current,valid_until.isoformat() if valid_until else None,campaign],
                          ensure_ascii=True,separators=(",",":")).encode()
    digest = hmac.new(secret,b"wokker-password-change-state-v1\x00"+identity,hashlib.sha256).hexdigest()
    return digest, current, temporary, valid_until


def issue(user_id, login, password, secret, previous_key):
    if not enabled() or secret is None:
        return None
    cookie = secrets.token_urlsafe(32)
    digest = token_digest(cookie, secret)
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        state = _locked_state(cur, user_id, secret)
        if not state or not verify_password(password, state[1]):
            return None
        # The login retrieved before the users lock must still name this account.
        cur.execute("SELECT 1 FROM users WHERE user_id=%s AND login=%s", (user_id,login))
        if cur.fetchone() is None:
            return None
        _visible(cur, "wokker_employee_browser_challenge")
        cur.execute("""INSERT INTO wokker_employee_browser_challenge(user_id,token_digest,state_digest,expires_at)
                       VALUES (%s,%s,%s,LEAST(clock_timestamp()+%s*interval '1 second',%s))
                       ON CONFLICT(user_id) DO UPDATE SET token_digest=excluded.token_digest,
                       state_digest=excluded.state_digest,expires_at=excluded.expires_at""",
                    (user_id,digest,state[0],TTL,state[3]))
        if previous_key:
            cur.execute("DELETE FROM web_sessions WHERE token=%s", (previous_key,))
    return cookie


def _find_locked(cur, digest, secret):
    _visible(cur, "wokker_employee_browser_challenge")
    cur.execute("SELECT user_id FROM wokker_employee_browser_challenge WHERE token_digest=%s", (digest,))
    row = cur.fetchone()
    if row is None:
        return None
    uid = row[0]
    state = _locked_state(cur, uid, secret)
    if state is None:
        return None
    cur.execute("""SELECT state_digest FROM wokker_employee_browser_challenge
                   WHERE user_id=%s AND token_digest=%s AND expires_at>clock_timestamp() FOR UPDATE""",
                (uid,digest))
    row = cur.fetchone()
    if row is None or not hmac.compare_digest(row[0], state[0]):
        return None
    return uid, state


def available(cookie, secret):
    digest = token_digest(cookie, secret)
    if not enabled() or not digest:
        return False
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        return _find_locked(cur,digest,secret) is not None


def cancel(cookie, secret):
    # No account state is mutated; an already rotated token is unaffected.
    digest = token_digest(cookie,secret)
    if not enabled() or not digest:
        return
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        _visible(cur, "wokker_employee_browser_challenge")
        cur.execute("DELETE FROM wokker_employee_browser_challenge WHERE token_digest=%s",(digest,))


def complete(cookie, permanent, secret, session_key):
    """Atomically consume, replace the password, revoke sessions, issue the new session.
    session_key is a newly generated, domain-separated portal session digest.
    """
    digest = token_digest(cookie, secret)
    if not enabled() or not digest:
        return "invalid"
    password_hash = hash_password(permanent)
    with employee_auth_pool.sync_connection(get_conn) as db, db.cursor() as cur:
        found = _find_locked(cur,digest,secret)
        if found is None:
            return "invalid"
        uid,state = found
        if verify_password(permanent,state[1]):
            return "same"
        # Expiry must remain true even after the password hash verification.
        cur.execute("""DELETE FROM wokker_employee_browser_challenge
                       WHERE user_id=%s AND token_digest=%s AND expires_at>clock_timestamp()
                       RETURNING user_id""",(uid,digest))
        if cur.fetchone() is None:
            return "invalid"
        cur.execute("UPDATE users SET password_hash=%s WHERE user_id=%s",(password_hash,uid))
        if state[2]:
            cur.execute("DELETE FROM wokker_employee_first_login WHERE user_id=%s",(uid,))
        first.complete_campaign_locked(cur,uid)
        first.revoke_password_sessions(cur,uid)
        cur.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES(%s,%s,NOW())",
                    (session_key,uid))
    return "ok"
