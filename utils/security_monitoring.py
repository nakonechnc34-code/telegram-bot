"""Read-only diagnostics; no secrets, scanner paths or medical payloads."""
from datetime import datetime, timezone
import os
import re
import socket
import threading
import time

from psycopg2.extras import RealDictCursor
from db import get_conn
from utils.auth_helpers import _is_hr_or_super

_probe_slot = threading.Lock()
_MONTHS = {name: i for i, name in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
_VERSION = re.compile(
    r"ClamAV ([0-9][A-Za-z0-9.+_-]{0,39})/([0-9]{1,12})/"
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) ([A-Z][a-z]{2}) +([0-9]{1,2}) "
    r"([0-9]{2}):([0-9]{2}):([0-9]{2}) ([0-9]{4})"
)
MAX_SIGNATURE_AGE_HOURS = 48


def _command(path, command):
    # Only callers' fixed diagnostic commands, never arbitrary user input.
    if command not in (b"zPING\0", b"zVERSION\0"):
        raise ValueError("Invalid probe command")
    deadline = time.monotonic() + 2
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        def remaining():
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError()
            sock.settimeout(left)
        remaining()
        sock.connect(path)
        remaining()
        sock.sendall(command)
        reply = bytearray()
        while len(reply) < 1024:
            remaining()
            chunk = sock.recv(1024 - len(reply))
            if not chunk:
                break
            reply.extend(chunk)
            if b"\0" in reply:
                if reply.count(0) == 1 and reply.endswith(b"\0"):
                    return bytes(reply[:-1]).decode("ascii")
                break
    raise ValueError("Malformed scanner response")


def parse_version(reply, now):
    result = {"engine_version": None, "database_version": None,
              "signature_date": None, "signature_age_hours": None, "freshness": "unknown"}
    match = _VERSION.fullmatch(reply)
    if not match:
        return result
    engine, version, month, day, hour, minute, second, year = match.groups()
    result.update(engine_version=engine, database_version=version)
    # The staging scanner explicitly runs in UTC. Without an explicit operator
    # confirmation of UTC on other deployments, do not infer database age.
    if os.environ.get("MEDICAL_CLAMD_TIMEZONE") != "UTC":
        return result
    try:
        built = datetime(int(year), _MONTHS[month], int(day), int(hour),
                         int(minute), int(second), tzinfo=timezone.utc)
        age = (now - built).total_seconds() / 3600
        if age < 0:
            return result
        result.update(signature_date=built.isoformat(), signature_age_hours=round(age, 1),
                      freshness="stale" if age > MAX_SIGNATURE_AGE_HOURS else "fresh")
    except (ValueError, KeyError):
        pass
    return result


def scanner_status():
    now = datetime.now(timezone.utc)
    result = {"checked_at": now.isoformat(), "availability": "unavailable",
              **parse_version("", now)}
    path = os.environ.get("MEDICAL_CLAMD_SOCKET", "")
    if not path.startswith("/"):
        result["availability"] = "not_configured"
        return result
    if not _probe_slot.acquire(blocking=False):
        result["availability"] = "busy"
        return result
    try:
        if _command(path, b"zPING\0") != "PONG":
            return result
        result["availability"] = "available"
        result.update(parse_version(_command(path, b"zVERSION\0"), now))
    except (OSError, ValueError):
        pass
    finally:
        _probe_slot.release()
    return result


def security_overview(actor_id):
    """Check current role in the database; return bounded, metadata-only events."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT is_admin,is_super_admin,is_fired,position FROM users WHERE user_id=%s FOR SHARE",
                        (actor_id,))
            actor = cur.fetchone()
            if (not actor or actor["is_fired"] or
                    (actor["position"] or "").strip().casefold() == "тайный гость"
                    or not _is_hr_or_super(actor)):
                return None
            cur.execute("""
                SELECT verdict,COUNT(*) AS count FROM medical_scan_audit
                WHERE created_at >= NOW() - INTERVAL '24 hours' GROUP BY verdict
            """)
            counts = {"blocked": 0, "unavailable": 0}
            counts.update({r["verdict"]: r["count"] for r in cur.fetchall()})
            cur.execute("""
                SELECT id::text AS id,operation,verdict,created_at
                FROM medical_scan_audit ORDER BY id DESC LIMIT 101
            """)
            events = cur.fetchall()
    return {"scanner": scanner_status(), "last_24h": counts,
            "events": [{"id": r["id"], "operation": r["operation"], "verdict": r["verdict"],
                        "created_at": r["created_at"].isoformat()} for r in events[:100]],
            "truncated": len(events) > 100}
