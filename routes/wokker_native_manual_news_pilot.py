"""Short-lived Android v9 manual test receipt; never an ordinary News publication."""
from dataclasses import dataclass, field
import hashlib
import os
import re
import time

from psycopg2.extras import RealDictCursor
from config import SESSION_TTL_DAYS
from db import get_conn
from routes.wokker_native_home import _RESTAURANT_ACTIVE, home_access

BASE = 9000000000000000000
MAX_I64 = 9223372036854775807
PREFIX = "Тест уведомления: "
_LOGIN = re.compile(r"[a-z]{3}[0-9]{2}")
_PROJECT = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")
_DIGEST = re.compile(r"[a-f0-9]{64}")
_REQUIRED = ("WOKKER_NATIVE_ANDROID_ENABLED", "WOKKER_NATIVE_ANDROID_UPDATE_ENABLED",
             "WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED", "WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_ENABLED")


_SERVER_TEST = "WOKKER_NATIVE_ANDROID_OWNER_NEWS_TEST"
_SERVER_PROJECT = "wokker-62b62"
_SERVER_WINDOW = 900


class PilotBlocked(RuntimeError):
    pass


@dataclass(frozen=True)
class Scope:
    login: str = field(repr=False)
    news_id: int = field(repr=False)
    title_sha256: str = field(repr=False)
    project: str = field(repr=False)
    installed: int = 9
    deadline: int = field(default=0, repr=False)
    mode: str = "legacy"


@dataclass(frozen=True)
class Device:
    user_id: int = field(repr=False)
    session: str = field(repr=False)
    digest: str = field(repr=False)
    token: str = field(repr=False, compare=False)


def _member(login, raw):
    entries = tuple(value.strip() for value in raw.split(","))
    return len(entries) <= 25 and all(_LOGIN.fullmatch(value) for value in entries) and login in entries


def server_test_scope(env=None):
    """Fixed Android build, one admin, one reviewed news item and a short deadline."""
    env = os.environ if env is None else env
    arm = env.get(_SERVER_TEST, "")
    if not isinstance(arm, str) or len(arm) > 120:
        return None
    match = re.fullmatch(r"(check|send):([a-z]{3}[0-9]{2}):([1-9][0-9]{0,18}):([a-f0-9]{64}):([1-9][0-9]{9})", arm)
    if not match:
        return None
    mode, login, raw_id, digest, expires = match.groups()
    deadline = int(expires)
    if not 0 < deadline - time.time() <= _SERVER_WINDOW or int(raw_id) > MAX_I64:
        return None
    if any(env.get(k) != "1" for k in ("WOKKER_NATIVE_ANDROID_ENABLED",
           "WOKKER_NATIVE_ANDROID_UPDATE_ENABLED", "WOKKER_ANDROID_PUSH_ENROLL_ALL")):
        return None
    if any(env.get(k) == "1" for k in ("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED",
           "WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_ENABLED", "WOKKER_WORK_PUSH_ENABLED",
           "WOKKER_WORK_PUSH_STAFF_DELIVERY", "WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS",
           "WOKKER_NOTIFICATION_OUTBOX_RELEASE", "WOKKER_NOTIFICATION_OUTBOX_SCHEDULE",
           "WOKKER_NOTIFICATION_OUTBOX_ORDERS", "WOKKER_NOTIFICATION_OUTBOX_NEWS",
           "WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS")):
        return None
    if env.get("WOKKER_NATIVE_ANDROID_ALL_STAFF") != "1" and not _member(
            login, env.get("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", "")):
        return None
    if env.get("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF") != "1" and not _member(
            login, env.get("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", "")):
        return None
    return Scope(login, int(raw_id), digest, _SERVER_PROJECT, 14, deadline, mode)


def scope_from_env(env=None):
    env = os.environ if env is None else env
    if _SERVER_TEST in env:
        scope = server_test_scope(env)
        return scope if scope and scope.mode == "send" else None
    if any(env.get(flag) != "1" for flag in _REQUIRED):
        return None
    # Independent owner-only lane is never combined with normal work-event staging/delivery.
    if env.get("WOKKER_WORK_PUSH_ENABLED") == "1" or any(
        env.get("WOKKER_NOTIFICATION_OUTBOX_" + kind) == "1"
        for kind in ("RELEASE", "SCHEDULE", "ORDERS", "NEWS", "MEDBOOKS")
    ):
        return None
    login = env.get("WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_LOGIN", "")
    raw_id = env.get("WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_NEWS_ID", "")
    digest = env.get("WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_TITLE_SHA256", "")
    project = env.get("WOKKER_FCM_PROJECT_ID", "")
    if not (_LOGIN.fullmatch(login) and _PROJECT.fullmatch(project) and _DIGEST.fullmatch(digest)
            and re.fullmatch(r"[1-9][0-9]{0,18}", raw_id) and int(raw_id) <= MAX_I64):
        return None
    if env.get("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS", "").strip() != login:
        return None
    if env.get("WOKKER_NATIVE_ANDROID_ALL_STAFF") != "1" and not _member(
            login, env.get("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", "")):
        return None
    if env.get("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF") != "1" and not _member(
            login, env.get("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", "")):
        return None
    return Scope(login, int(raw_id), digest, project)


def can_open(scope, account):
    return bool(scope and account and account.get("login") == scope.login and
                account.get("is_super_admin") is True and not account.get("is_fired") and
                " ".join((account.get("position") or "").casefold().split()) not in {"тайный гость", "аудитор"})


def is_pilot_notice(ident):
    return type(ident) is int and BASE <= ident <= MAX_I64


def _owner_device(cur, scope, *, reserve=False):
    lock = "UPDATE" if reserve else "SHARE"
    # Enrollment and issuance use this same user lock order before session rows.
    cur.execute(f"SELECT * FROM users WHERE login=%s ORDER BY user_id LIMIT 2 FOR {lock}", (scope.login,))
    accounts = cur.fetchall()
    if len(accounts) != 1 or not can_open(scope, accounts[0]):
        raise PilotBlocked("owner_missing_or_ineligible")
    account = accounts[0]
    cur.execute("""SELECT d.session_key,d.token_digest,d.provider_token,d.installed,d.work_consent
                     FROM wokker_native_push_devices d JOIN web_sessions s ON s.token=d.session_key
                     WHERE s.user_id=%s AND d.expires_at>now() AND s.last_used_at>now()-%s*interval '1 day'
                     ORDER BY d.session_key LIMIT 2 FOR SHARE OF d,s""",
                (account["user_id"],SESSION_TTL_DAYS))
    devices = cur.fetchall()
    if len(devices) != 1:
        raise PilotBlocked("device_missing_or_ambiguous")
    device = devices[0]
    if device["work_consent"] is not True or device["installed"] != scope.installed:
        raise PilotBlocked("requires_explicit_v9_work_consent" if scope.installed == 9 else "requires_explicit_v14_work_consent")
    return account, Device(account["user_id"], device["session_key"], device["token_digest"], device["provider_token"])


def _news_title(cur, scope, account):
    # Same live audience checks as routes/wokker_native_home.read_news, restricted
    # to the reviewed identifier. Read only title; bodies/files never enter the pilot.
    if not home_access(account).get("news"):
        raise PilotBlocked("news_not_currently_allowed")
    cur.execute(f"""SELECT n.title FROM news n LEFT JOIN restaurants r ON r.key=n.restaurant_key
                     WHERE n.id=%s AND n.status='published'
                     AND (NULLIF(n.restaurant_key,'') IS NULL OR
                          (n.restaurant_key=%s AND r.key IS NOT NULL AND {_RESTAURANT_ACTIVE}))
                     FOR SHARE OF n""", (scope.news_id,account.get("restaurant_key")))
    row = cur.fetchone()
    title = row["title"] if row else None
    if (not isinstance(title,str) or not title.strip() or len(PREFIX)+len(title)>240 or
            any(ord(c)<32 for c in title) or hashlib.sha256(title.encode("utf-8")).hexdigest()!=scope.title_sha256):
        raise PilotBlocked("reviewed_news_changed_or_unavailable")
    return title


def _available_slot(cur, scope, user_id):
    cur.execute("""SELECT 1 FROM wokker_android_manual_news_pilot
                     WHERE user_id=%s AND (news_id=%s OR created_at>now()-interval '24 hours') LIMIT 1""",
                (user_id,scope.news_id))
    if cur.fetchone() is not None:
        raise PilotBlocked("already_claimed_or_quota")


def lookup(scope, *, expected=None, reserve=False, connection=None):
    if scope is None:
        raise PilotBlocked("disabled")
    factory = connection or get_conn
    with factory() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        account, device = _owner_device(cur,scope,reserve=reserve)
        if expected is not None and device != expected:
            raise PilotBlocked("current_device_changed")
        _news_title(cur,scope,account)
        _available_slot(cur,scope,device.user_id)
        if not reserve:
            return device, None
        cur.execute("""INSERT INTO wokker_android_manual_news_pilot
                          (user_id,session_key,token_digest,news_id,title_sha256,expires_at)
                       VALUES(%s,%s,%s,%s,%s,now()+interval '5 minutes')
                       ON CONFLICT(user_id,news_id) DO NOTHING RETURNING id""",
                    (device.user_id,device.session,device.digest,scope.news_id,scope.title_sha256))
        receipt = cur.fetchone()
        if not receipt:
            raise PilotBlocked("already_claimed_or_quota")
        return device, receipt["id"]


def read_notice(scope, key, uid, notice_id, *, connection=None):
    """Recheck opt-in/device/source at push display and again on exact immutable tap."""
    if scope is None or (notice_id is not None and not is_pilot_notice(notice_id)):
        return None
    factory = connection or get_conn
    with factory() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        try:
            account, device = _owner_device(cur,scope)
            if device.session != key or device.user_id != uid:
                return None
            title = _news_title(cur,scope,account)
        except PilotBlocked:
            return None
        cur.execute("""SELECT id FROM wokker_android_manual_news_pilot WHERE user_id=%s AND session_key=%s
                         AND token_digest=%s AND news_id=%s AND title_sha256=%s AND expires_at>now()
                         AND (%s::bigint IS NULL OR id=%s::bigint) LIMIT 2""",
                    (uid,key,device.digest,scope.news_id,scope.title_sha256,notice_id,notice_id))
        rows = cur.fetchall()
        if len(rows) != 1:
            return None
        ident = str(rows[0]["id"])
        return ({"notice":ident} if notice_id is None else
                {"notice":ident,"target":"news","title":PREFIX+title})
