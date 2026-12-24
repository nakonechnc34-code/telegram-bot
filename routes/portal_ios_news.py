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
from utils.wokker_notification_contract import (AUDIENCE, STAFF_TRANSACTION, staff_audience,
    V7_POINT_CAPABILITY, v7_point_transaction, v7_point_enabled)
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
    if AUDIENCE in os.environ:
        return None
    value = os.getenv("WOKKER_IOS_NEWS_PILOT_LOGIN", "").strip().lower()
    return value if _PILOT_LOGIN.fullmatch(value) else None


def _matches_audience(user):
    actual = (user or {}).get("login")
    if staff_audience(os.environ):
        return bool(_staff_account(user) and isinstance(actual, str) and actual.strip())
    allowed = _pilot_login()
    return bool(allowed and isinstance(actual, str) and actual.lower() == allowed)


def public_key_for(user):
    return public_key() if _matches_audience(user) else None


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
    if (os.getenv("WOKKER_IOS_NEWS_ENROLLMENT") != "1"
            or (not staff_audience(os.environ) and _pilot_login() is None)):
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


SCHEDULE_PATH = "/api/portal/mobile/ios-schedule/subscription"


def schedule_enrollment():
    return (os.getenv("WOKKER_NOTIFICATION_UNIFIED") == "1"
            and os.getenv("WOKKER_IOS_SCHEDULE_ENROLLMENT") == "1")


def sync_save(session_key, endpoint=None, keys=None, schedule=False, point_v7=False):
    """Lock account then session in the same order as account security writes."""
    table = "wokker_work.schedule_subscriptions" if schedule else "wokker_ios_news.subscriptions"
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
            if staff_audience(os.environ):
                cur.execute("SELECT 1 FROM public.control_guest_identity_history WHERE user_id=%s", (uid,))
                if cur.fetchone():
                    return False
            if schedule:
                from routes import mobile_week
                if not schedule_enrollment():
                    return False
                cur.execute("SELECT user_id,login,position,restaurant_key,is_super_admin,is_fired,office_employee "
                            "FROM public.users WHERE user_id=%s", (uid,))
                account = cur.fetchone()
                if (not mobile_week.candidate(account)
                        or not mobile_week._active_point(cur, account, session_key)
                        or mobile_week._unique_role(cur, account["position"]) is None):
                    return False
            role = role_for(account.get("position"), account.get("is_super_admin") is True)
            if (not _matches_audience(account) or not _staff_account(account)
                    or action_scope(role, ENTRY_ACTION["staff"]) == Scope.NONE):
                return False
            # users.login is case-sensitive UNIQUE; normal sign-in is not.
            # Ambiguous historic twins cannot share enrollment.
            cur.execute("SELECT user_id FROM public.users WHERE lower(login) = lower(%s) LIMIT 2",
                        (account["login"],))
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
            cur.execute(f"DELETE FROM {table} WHERE session_key = %s",
                        (session_key,))
        else:
            # Account lock serializes all enrollment attempts for the selected login.
            # Do not silently move consent or replace a different registered device.
            cur.execute(
                f"SELECT 1 FROM {table} s "
                "JOIN public.web_sessions w ON w.token=s.session_key "
                "WHERE w.user_id=%s AND w.token<>%s LIMIT 1",
                (uid, session_key),
            )
            if cur.fetchone():
                raise PilotDeviceAlreadyBound()
            if os.getenv("WOKKER_NOTIFICATION_UNIFIED") == "1":
                # Both topics must belong to one installed, authenticated device.
                other = "wokker_ios_news.subscriptions" if schedule else "wokker_work.schedule_subscriptions"
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 901))", (endpoint,))
                cur.execute(f"""SELECT 1 FROM {other} s JOIN public.web_sessions w ON w.token=s.session_key
                              WHERE (w.user_id=%s OR s.endpoint=%s) AND
                              (s.session_key,s.endpoint,s.p256dh,s.auth) IS DISTINCT FROM (%s,%s,%s,%s)""",
                            (uid, endpoint, session_key, endpoint, keys["p256dh"], keys["auth"]))
                if cur.fetchone():
                    raise PilotDeviceAlreadyBound()
            cur.execute(
                f"INSERT INTO {table}(session_key, endpoint, p256dh, auth) "
                "VALUES (%s, %s, %s, %s) ON CONFLICT(session_key) DO UPDATE SET "
                "endpoint = EXCLUDED.endpoint, p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth, "
                "consented_at = clock_timestamp()",
                (session_key, endpoint, keys["p256dh"], keys["auth"]),
            )
            if schedule:
                cur.execute("""SELECT 1 FROM pg_attribute WHERE attrelid='wokker_work.schedule_subscriptions'::regclass
                               AND attname='point_v7' AND NOT attisdropped""")
                if cur.fetchone():
                    cur.execute("UPDATE wokker_work.schedule_subscriptions SET point_v7=%s WHERE session_key=%s",
                                (point_v7 is True and v7_point_enabled(os.environ),session_key))
                elif point_v7:
                    conn.rollback()
                    return False
    return True


@_ROUTES.post(SCHEDULE_PATH)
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
        body = json.loads(raw)
        point_v7 = False
        if isinstance(body,dict) and 'capability' in body:
            if request.path != SCHEDULE_PATH or body.pop('capability') != V7_POINT_CAPABILITY:
                raise ValueError('invalid capability')
            point_v7 = v7_point_enabled(os.environ)
        endpoint, keys = _parse(body)
    except (ValueError, RecursionError):
        return _json({"error": "invalid_subscription"}, status=400)
    # Revocation must remain possible when new enrollment is paused.
    schedule = request.path == SCHEDULE_PATH
    if endpoint is not None and (public_key() is None or (schedule and not schedule_enrollment())):
        return _json({"error": "unavailable"}, status=404)
    try:
        accepted = await _run(sync_save, session_key, endpoint, keys, schedule, *((True,) if point_v7 else ()))
    except (errors.UniqueViolation, PilotDeviceAlreadyBound):
        return _json({"error": "subscription_conflict"}, status=409)
    except DatabaseError:
        return _json({"error": "unavailable"}, status=503)
    if not accepted:
        return _json({"error": "unauthorized"}, status=401)
    return web.Response(status=204, headers={"Cache-Control": "no-store"})


def _open_work(session_key, handle, capability=None):
    from routes import mobile_week
    from utils.wokker_notification_news_runtime import _POSITION_LOCK
    from utils.wokker_notification_contract import Kind, event_enabled, cancellations_enabled
    pilot = _pilot_login()
    staff = staff_audience(os.environ)
    if not pilot and not staff:
        return None
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT pg_advisory_xact_lock_shared(%s,%s)", _POSITION_LOCK)
        if staff:
            cur.execute(STAFF_TRANSACTION)
        cancellations = cancellations_enabled(os.environ)
        if cancellations:
            cur.execute("SET LOCAL wokker_work.allow_cancellation = 'on'")
        if staff and capability == V7_POINT_CAPABILITY and v7_point_enabled(os.environ):
            cur.execute(v7_point_transaction(os.environ))
            cur.execute("""SELECT t.restaurant_key AS destination,t.work_date,t.revision,t.cancelled_from,
                                  u.user_id,u.login,u.position,u.restaurant_key,u.is_super_admin,
                                  u.office_employee,u.is_fired
                           FROM wokker_work.v7_ios_open(%s::uuid,%s) t
                           JOIN public.users u ON t.uid=u.user_id""", (handle,session_key))
            point = cur.fetchone()
            if point:
                if not _matches_audience(point) or not _staff_account(point) or not schedule_enrollment() \
                        or not event_enabled(Kind.SCHEDULE_PUBLISHED):
                    return None
                return mobile_week.read_v7_notice_projection(cur,point,session_key,point["work_date"],
                    point["destination"],point["revision"],capability=capability,
                    cancelled_from=point["cancelled_from"])
        cur.execute("""SELECT t.kind,t.work_date,t.revision,u.user_id,u.login,u.position,u.restaurant_key,
                              u.is_super_admin,u.office_employee,u.is_fired
                       FROM wokker_work.ios_open(%s::uuid,%s,%s) t
                       JOIN public.users u ON t.uid=u.user_id""", (handle, session_key, pilot))
        row = cur.fetchone()
        if not row or not _matches_audience(row) or not _staff_account(row):
            return None
        if row["kind"] == Kind.NEWS_PUBLISHED.value and event_enabled(Kind.NEWS_PUBLISHED):
            return {"target": "news"}
        if (row["kind"] != Kind.SCHEDULE_PUBLISHED.value or not schedule_enrollment()
                or not event_enabled(Kind.SCHEDULE_PUBLISHED)):
            return None
        day = row["work_date"]
        today = mobile_week._today()
        result = {"target": "personal_schedule",
                  "week": "next" if (day - today).days + today.weekday() >= 7 else "current"}
        if not mobile_week.read_published_day_notice(cur, row, session_key, day, row["revision"]):
            if not cancellations or not mobile_week.read_confirmed_cancellation(
                    cur, row, session_key, day, row["revision"]):
                return None
            result["cancelled_day"] = day.isoformat()
        return result


@_ROUTES.post("/api/portal/mobile/ios-work/open")
async def open_work(request):
    from routes.portal_pilot import primary_enabled
    if (not primary_enabled(request) or os.getenv("WOKKER_NOTIFICATION_UNIFIED") != "1"
            or public_key() is None):
        return _json({"error": "unavailable"}, status=404)
    if not is_portal_same_origin(request) or not is_mobile_portal_session(request):
        return _json({"error": "forbidden"}, status=403)
    session_key = _request_db_key(request)
    if not session_key:
        return _json({"error": "unauthorized"}, status=401)
    try:
        if request.content_type != "application/json" or not 1 <= (request.content_length or 0) <= 128:
            raise ValueError()
        body = await request.json()
        if (not isinstance(body, dict) or set(body) not in ({"handle"},{"handle","capability"}) or not isinstance(body["handle"], str)
                or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", body["handle"])):
            raise ValueError()
        if "capability" in body and body["capability"] != V7_POINT_CAPABILITY:
            raise ValueError("invalid capability")
        result = await _run(_open_work, session_key, body["handle"], *((body["capability"],) if "capability" in body else ()))
    except (ValueError, RecursionError):
        return _json({"error": "invalid_request"}, status=400)
    except DatabaseError:
        return _json({"error": "unavailable"}, status=503)
    return _json(result) if result else _json({"error": "forbidden"}, status=403)


def register(app):
    app.add_routes(_ROUTES)
