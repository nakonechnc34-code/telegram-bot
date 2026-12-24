"""Opt-in native Android release hints. No cloud transport is configured here."""
import hashlib
import os
from pathlib import Path
import re

from db import get_conn
from utils.wokker_notification_contract import V7_POINT_CAPABILITY, v7_android_registration
from routes.wokker_native_update import _PIN, _read_verified

TOKEN = re.compile(r"[A-Za-z0-9_:\-]{20,4096}")
MAX_VERSION = 2100000000
RELEASE_HINT = "android_release"


def registration(body):
    if not isinstance(body, dict) or set(body) not in ({"token", "versionCode"}, {"token", "versionCode", "workConsent"},
            {"token", "versionCode", "workConsent", "pointCapability"}):
        return None
    token, version = body["token"], body["versionCode"]
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return None
    if type(version) is not int or not 1 <= version <= MAX_VERSION:
        return None
    if 'workConsent' in body:
        if type(body['workConsent']) is not bool:
            return None
        if "pointCapability" in body:
            if body["pointCapability"] != V7_POINT_CAPABILITY or not body["workConsent"]:
                return None
            # The future binary advertises compatibility; permission remains
            # the existing enrollment, role, consent and authenticated session.
            return token, version, True, v7_android_registration(os.environ, version, body["pointCapability"])
        return token, version, body['workConsent']
    return token, version


def register(key, uid, expires, token, installed, work_consent=False, point_v7=False):
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    with get_conn() as conn, conn.cursor() as cur:
        # Serialize enrollment with a manual single-owner receipt targeting read.
        cur.execute("SELECT user_id FROM users WHERE user_id=%s FOR UPDATE", (uid,))
        if cur.fetchone() is None:
            return False
        # The session lock serializes registration with logout and another registration.
        cur.execute(
            "SELECT 1 FROM web_sessions WHERE token = %s AND user_id = %s FOR UPDATE",
            (key, uid),
        )
        if cur.fetchone() is None:
            return False
        # Prevent reassignment of a token enrolled by a different session.
        cur.execute(
            """DELETE FROM wokker_native_push_devices
               WHERE session_key = %s AND token_digest <> %s""",
            (key, digest),
        )
        cur.execute(
            """INSERT INTO wokker_native_push_devices
               (session_key, token_digest, provider_token, installed, expires_at, work_consent)
               VALUES (%s, %s, %s, %s, to_timestamp(%s), %s)
               ON CONFLICT (token_digest) DO UPDATE SET
                 installed = EXCLUDED.installed, expires_at = EXCLUDED.expires_at,
                 work_consent = EXCLUDED.work_consent
               WHERE wokker_native_push_devices.session_key = EXCLUDED.session_key
               RETURNING 1""",
            (key, digest, token, installed, expires, work_consent),
        )
        if cur.fetchone() is None:
            conn.rollback()
            return False
        cur.execute("""SELECT 1 FROM pg_attribute WHERE attrelid='public.wokker_native_push_devices'::regclass
                       AND attname='point_v7' AND NOT attisdropped""")
        if cur.fetchone():
            cur.execute("UPDATE wokker_native_push_devices SET point_v7=%s WHERE token_digest=%s AND session_key=%s",
                        (point_v7 is True,digest,key))
        elif point_v7:
            conn.rollback()
            return False
        return True


def active_registration(key, uid):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT 1 FROM wokker_native_push_devices d JOIN web_sessions s
               ON s.token = d.session_key WHERE d.session_key = %s AND
               s.user_id = %s AND d.expires_at > now()""",
            (key, uid),
        )
        return cur.fetchone() is not None


def revoke(key):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM wokker_native_push_devices WHERE session_key = %s", (key,))


def prune_expired():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM wokker_native_push_devices WHERE expires_at <= now()")


def pinned_release():
    """Only operator-pinned existing byte-for-byte verified APKs can cause a hint."""
    directory = os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_DIR", "")
    pin = _PIN.fullmatch(os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", ""))
    if not directory or not Path(directory).is_absolute() or pin is None:
        return None
    version = int(pin[1])
    if not 1 <= version <= MAX_VERSION:
        return None
    try:
        _read_verified(directory, pin[1], pin[2])
    except (OSError, ValueError):
        return None
    return version


def candidates():
    # Keep a bounded snapshot. Recheck session, opt-in and version during claim.
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT d.session_key, s.user_id FROM wokker_native_push_devices d
               JOIN web_sessions s ON s.token = d.session_key
               WHERE d.expires_at > now() ORDER BY d.session_key LIMIT 25"""
        )
        return cur.fetchall()


def claim(key, uid, version):
    """Claim at most once per token/version, including across worker processes."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """SELECT d.token_digest, d.provider_token FROM wokker_native_push_devices d
               JOIN web_sessions s ON s.token = d.session_key
               WHERE d.session_key = %s AND s.user_id = %s AND d.expires_at > now()
               AND d.installed < %s FOR UPDATE OF d, s""",
            (key, uid, version),
        )
        row = cur.fetchone()
        if row is None:
            return None
        digest, token = row
        cur.execute(
            """INSERT INTO wokker_native_push_receipts (token_digest, last_version)
               VALUES (%s, %s)
               ON CONFLICT (token_digest) DO UPDATE SET last_version = EXCLUDED.last_version
               WHERE wokker_native_push_receipts.last_version < EXCLUDED.last_version
               RETURNING 1""",
            (digest, version),
        )
        return token if cur.fetchone() is not None else None


def dispatch_fixture(send, eligible, *, release=pinned_release, list_devices=candidates, reserve=claim):
    """Synthetic sender contract only: no production route, scheduler or FCM HTTP call.

    Claims are intentionally consumed on failure rather than retried. A real network
    sender needs a separate reviewed transport/revocation design before it is wired.
    """
    if os.getenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED") != "1":
        return 0
    version = release()
    if version is None:
        return 0
    count = 0
    for key, uid in list_devices():
        if not eligible(uid):
            continue
        token = reserve(key, uid, version)
        if token is not None:
            send(token, {"kind": RELEASE_HINT})
            count += 1
    return count
