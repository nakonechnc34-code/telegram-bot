"""Opaque mobile bearer credentials. Legacy sessions are resolved by their own modules."""
import hashlib
import re
import secrets
from uuid import uuid4

import config
import db

ACCESS_SECONDS = 15 * 60
SESSION_DAYS = 14
ACCESS = re.compile(r"wma_[A-Za-z0-9_-]{43}\Z")
REFRESH = re.compile(r"wmr_[A-Za-z0-9_-]{43}\Z")


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def bearer(request):
    header = getattr(request, "headers", {}).get("Authorization", "")
    return header[7:] if header.startswith("Bearer ") else ""


def has_mobile_bearer(request):
    token = bearer(request).strip()
    return bool(ACCESS.fullmatch(token) or REFRESH.fullmatch(token))


def eligible(user):
    return user and not user["is_fired"] and not user["mobile_access_blocked"]


def _tokens():
    return {"access_token": "wma_" + secrets.token_urlsafe(32),
            "refresh_token": "wmr_" + secrets.token_urlsafe(32),
            "expires_in": ACCESS_SECONDS}


async def issue_session(request, verified_user):
    """Serialize issuance with changes that invalidate an already verified password."""
    credentials = _tokens()
    async with db.get_pool(request.app).acquire() as conn, conn.transaction():
        user = await conn.fetchrow("SELECT * FROM users WHERE user_id=$1 FOR UPDATE", verified_user["user_id"])
        if (not eligible(user) or user["password_hash"] != verified_user["password_hash"]
                or user["login"] != verified_user["login"]):
            return None
        await conn.execute("""
            DELETE FROM mobile_sessions WHERE user_id=$1 AND expires_at <= clock_timestamp()
        """, user["user_id"])
        family = uuid4()
        await conn.execute("""
            INSERT INTO mobile_sessions(id,user_id,access_hash,access_expires_at,expires_at)
            VALUES($1,$2,$3,clock_timestamp()+make_interval(secs=>$4),clock_timestamp()+make_interval(days=>$5))
        """, family, user["user_id"], token_digest(credentials["access_token"]), ACCESS_SECONDS, SESSION_DAYS)
        await conn.execute("INSERT INTO mobile_refresh_tokens(digest,session_id) VALUES($1,$2)",
                           token_digest(credentials["refresh_token"]), family)
    return credentials


async def rotate_or_revoke(request, token, *, logout=False):
    """Always lock the account before the session, matching the revocation trigger."""
    if not isinstance(token, str) or not REFRESH.fullmatch(token):
        return None
    digest = token_digest(token)
    async with db.get_pool(request.app).acquire() as conn, conn.transaction():
        owner = await conn.fetchrow("""
            SELECT s.id,s.user_id FROM mobile_refresh_tokens t
            JOIN mobile_sessions s ON s.id=t.session_id WHERE t.digest=$1
        """, digest)
        if not owner:
            return None
        user = await conn.fetchrow("SELECT * FROM users WHERE user_id=$1 FOR UPDATE", owner["user_id"])
        if not eligible(user):
            return None
        family = await conn.fetchval("""
            SELECT id FROM mobile_sessions WHERE id=$1 AND revoked_at IS NULL
            AND expires_at > clock_timestamp() FOR UPDATE
        """, owner["id"])
        if family is None:
            return None
        if not logout:
            consumed = await conn.fetchval("""
                UPDATE mobile_refresh_tokens SET used_at=clock_timestamp()
                WHERE session_id=$1 AND digest=$2 AND used_at IS NULL RETURNING digest
            """, family, digest)
            if consumed:
                credentials = _tokens()
                await conn.execute("""
                    UPDATE mobile_sessions SET access_hash=$2,
                        access_expires_at=LEAST(expires_at,clock_timestamp()+make_interval(secs=>$3))
                    WHERE id=$1
                """, family, token_digest(credentials["access_token"]), ACCESS_SECONDS)
                await conn.execute("INSERT INTO mobile_refresh_tokens(digest,session_id) VALUES($1,$2)",
                                   token_digest(credentials["refresh_token"]), family)
                return credentials
        # A previously consumed refresh authenticates logout but never issues new credentials.
        await conn.execute("UPDATE mobile_sessions SET revoked_at=clock_timestamp() WHERE id=$1", family)
    return None


async def resolve_mobile_user(request):
    token = bearer(request)
    if not config.ENABLE_MOBILE_SESSIONS or not ACCESS.fullmatch(token):
        return None
    async with db.get_pool(request.app).acquire() as conn:
        row = await conn.fetchrow("""
            SELECT u.* FROM mobile_sessions s JOIN users u ON u.user_id=s.user_id
            WHERE s.access_hash=$1 AND s.revoked_at IS NULL
              AND LEAST(s.access_expires_at,s.expires_at)>clock_timestamp()
              AND NOT u.is_fired AND NOT u.mobile_access_blocked
        """, token_digest(token))
    return dict(row, wokker_mobile=True) if row else None
