"""Opt-in only for installed iPhone Wokker PWA. No sending or legacy push access."""
import base64
import json
import os
import re
from urllib.parse import urlsplit

from aiohttp import web
from cryptography.hazmat.primitives.asymmetric import ec
from psycopg2 import Error as DatabaseError, errors
from psycopg2.extras import RealDictCursor

from config import SESSION_TTL_DAYS
from db import _run, get_conn
from utils.portal_staff_orders_policy import role_for
from utils.portal_policy import ENTRY_ACTION, Scope, action_scope
from routes.portal_session import (
    _json, _request_db_key, _staff_account,
    is_mobile_portal_session, is_portal_same_origin,
)

PATH = "/api/portal/mobile/ios-news/subscription"
_MAX_JSON = 4096
_ROUTES = web.RouteTableDef()
_ALPHABET = re.compile(r"[A-Za-z0-9_-]+")
_PILOT_LOGIN = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


class PilotDeviceAlreadyBound(Exception):
    pass


def _pilot_login():
    value = os.getenv("WOKKER_IOS_NEWS_PILOT_LOGIN", "").strip().lower()
    return value if _PILOT_LOGIN.fullmatch(value) else None


def _matches_pilot(user):
    allowed = _pilot_login()
    actual = (user or {}).get("login")
    return bool(allowed and isinstance(actual, str) and actual.lower() == allowed)


def public_key_for(user):
    return public_key() if _matches_pilot(user) else None


def _key(value, size):
    if (not isinstance(value, str) or len(value) != (size * 8 + 5) // 6
            or not _ALPHABET.fullmatch(value)):
        raise ValueError("invalid key")
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if len(raw) != size or base64.urlsafe_b64encode(raw).decode().rstrip("=") != value:
        raise ValueError("invalid key")
    return raw


def _point(value):
    raw = _key(value, 65)
    if raw[0] != 4:
        raise ValueError("invalid public point")
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def public_key():
    if os.getenv("WOKKER_IOS_NEWS_ENROLLMENT") != "1" or _pilot_login() is None:
        return None
    value = os.getenv("WOKKER_IOS_NEWS_PUBLIC_KEY", "")
    try:
        _point(value)
    except ValueError:
        return None
    return value


def _valid_endpoint(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return False
    if any(not 33 <= ord(c) <= 126 for c in value) or any(c in value for c in "\\#?"):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return bool(
        parts.scheme == "https"
        and re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)*push\.apple\.com", parts.netloc)
        and parts.path and parts.path != "/" and not parts.path.startswith("//")
    )


def _parse(body):
    if body == {"action": "unsubscribe"}:
        return None, None
    if (not isinstance(body, dict) or set(body) != {"action", "consent", "subscription"}
            or body["action"] != "subscribe" or body["consent"] is not True):
        raise ValueError("invalid consent")
    sub = body["subscription"]
    if not isinstance(sub, dict) or set(sub) != {"endpoint", "keys"}:
        raise ValueError("invalid subscription")
    keys = sub["keys"]
    if (not _valid_endpoint(sub["endpoint"]) or not isinstance(keys, dict)
            or set(keys) != {"p256dh", "auth"}):
        raise ValueError("invalid subscription")
    _point(keys["p256dh"])
    _key(keys["auth"], 16)
    return sub["endpoint"], keys


def sync_save(session_key, endpoint=None, keys=None):
    """Lock account then session in the same order as account security writes."""
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT user_id FROM public.web_sessions WHERE token = %s", (session_key,))
        hit = cur.fetchone()
        if not hit:
            return False
        uid = hit["user_id"]
        cur.execute(
            "SELECT is_fired, position, is_super_admin, login FROM public.users WHERE user_id = %s FOR UPDATE",
            (uid,),
        )
        account = cur.fetchone()
        if not account:
            return False
        if endpoint is not None:
            role = role_for(account.get("position"), account.get("is_super_admin") is True)
            if (not _matches_pilot(account) or not _staff_account(account)
                    or action_scope(role, ENTRY_ACTION["staff"]) == Scope.NONE):
                return False
            # users.login is case-sensitive UNIQUE; normal sign-in is not.
            # Ambiguous historic twins must never share the pilot permission.
            cur.execute("SELECT user_id FROM public.users WHERE lower(login) = %s LIMIT 2", (_pilot_login(),))
            if [r["user_id"] for r in cur.fetchall()] != [uid]:
                return False
        cur.execute(
            "SELECT 1 FROM public.web_sessions WHERE token = %s AND user_id = %s "
            "AND last_used_at >= clock_timestamp() - (%s * interval '1 day') FOR UPDATE",
            (session_key, uid, SESSION_TTL_DAYS),
        )
        if not cur.fetchone():
            return False
        if endpoint is None:
            cur.execute("DELETE FROM wokker_ios_news.subscriptions WHERE session_key = %s",
                        (session_key,))
        else:
            # Account lock serializes all enrollment attempts for the selected login.
            # Do not silently move consent or replace a different registered device.
            cur.execute(
                "SELECT 1 FROM wokker_ios_news.subscriptions s "
                "JOIN public.web_sessions w ON w.token=s.session_key "
                "WHERE w.user_id=%s AND w.token<>%s LIMIT 1",
                (uid, session_key),
            )
            if cur.fetchone():
                raise PilotDeviceAlreadyBound()
            cur.execute(
                "INSERT INTO wokker_ios_news.subscriptions(session_key, endpoint, p256dh, auth) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT(session_key) DO UPDATE SET "
                "endpoint = EXCLUDED.endpoint, p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth, "
                "consented_at = clock_timestamp()",
                (session_key, endpoint, keys["p256dh"], keys["auth"]),
            )
    return True


@_ROUTES.post(PATH)
async def subscription(request):
    from routes.portal_pilot import primary_enabled
    if not primary_enabled(request):
        return _json({"error": "unavailable"}, status=404)
    if not is_portal_same_origin(request):
        return _json({"error": "forbidden"}, status=403)
    session_key = _request_db_key(request)
    if not session_key or not is_mobile_portal_session(request):
        return _json({"error": "unauthorized"}, status=401)
    if request.content_type != "application/json":
        return _json({"error": "invalid_subscription"}, status=400)
    if request.content_length is not None and request.content_length > _MAX_JSON:
        return _json({"error": "too_large"}, status=413)
    raw = bytearray()
    async for chunk in request.content.iter_chunked(1024):
        raw.extend(chunk)
        if len(raw) > _MAX_JSON:
            return _json({"error": "too_large"}, status=413)
    try:
        endpoint, keys = _parse(json.loads(raw))
    except (ValueError, RecursionError):
        return _json({"error": "invalid_subscription"}, status=400)
    # Revocation must remain possible when new enrollment is paused.
    if endpoint is not None and public_key() is None:
        return _json({"error": "unavailable"}, status=404)
    try:
        accepted = await _run(sync_save, session_key, endpoint, keys)
    except (errors.UniqueViolation, PilotDeviceAlreadyBound):
        return _json({"error": "subscription_conflict"}, status=409)
    except DatabaseError:
        return _json({"error": "unavailable"}, status=503)
    if not accepted:
        return _json({"error": "unauthorized"}, status=401)
    return web.Response(status=204, headers={"Cache-Control": "no-store"})


def register(app):
    app.add_routes(_ROUTES)
