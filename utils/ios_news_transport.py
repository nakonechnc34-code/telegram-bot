"""One Apple Web Push attempt; caller must first admit the current news in DB.

No polling, retries, updates, or startup hooks in this module.
"""
import base64
import json
from uuid import UUID
from enum import Enum
import re
import ssl
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPusher
from urllib3 import PoolManager, Timeout

from utils.ios_news_destination import valid_endpoint, validate_key, validate_point


MARKER = b'{"kind":"wokker.ios.news.v1"}'
_SUBJECT = re.compile(r"mailto:[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}")


class Outcome(str, Enum):
    ACCEPTED = "accepted"
    EXPIRED = "expired"
    RATE_LIMITED = "rate_limited"
    REJECTED = "rejected"
    INVALID = "invalid"
    UNCERTAIN = "uncertain"


def build_vapid(private_pem, expected_public, subject):
    """Use only the dedicated iPhone key; refuse mismatched rollout config."""
    try:
        if not isinstance(subject, str) or not _SUBJECT.fullmatch(subject):
            return None
        validate_point(expected_public)
        vapid = Vapid.from_pem(private_pem)
        uncompressed = vapid.public_key.public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        actual = base64.urlsafe_b64encode(uncompressed).decode("ascii").rstrip("=")
        if actual != expected_public:
            return None
        return vapid
    except Exception:
        # Private key material must not propagate into diagnostics.
        return None


def new_pool():
    # A direct client: no environment proxy, credentials, or redirects.
    return PoolManager(
        num_pools=4, maxsize=2, ssl_context=ssl.create_default_context(),
        timeout=Timeout(connect=3.0, read=5.0),
    )


def send_once(pool, vapid, subject, endpoint, p256dh, auth, *, topic=None, handle=None):
    if topic is None and handle is None:
        marker = MARKER
    elif topic in ("news", "schedule") and isinstance(handle, UUID):
        marker = json.dumps({"kind": "wokker.ios." + topic + ".v2", "handle": str(handle)},
                            separators=(",", ":")).encode("ascii")
    else:
        return Outcome.INVALID
    if (vapid is None or not isinstance(subject, str) or not _SUBJECT.fullmatch(subject)
            or not valid_endpoint(endpoint)):
        return Outcome.INVALID
    try:
        validate_point(p256dh)
        validate_key(auth, 16)
        parts = urlsplit(endpoint)
        claims = {"aud": "https://" + parts.netloc, "sub": subject,
                  "exp": int(time.time()) + 600}
        headers = dict(vapid.sign(claims))
        body = WebPusher({"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
                         verbose=False).encode(marker, content_encoding="aes128gcm")["body"]
        headers.update({"Content-Encoding": "aes128gcm",
                        "Content-Type": "application/octet-stream", "TTL": "900"})
    except Exception:
        return Outcome.INVALID
    try:
        response = pool.request("POST", endpoint, body=body, headers=headers,
                                redirect=False, retries=False, preload_content=False,
                                timeout=Timeout(connect=3.0, read=5.0))
        try:
            status = response.status
        finally:
            response.close()
            response.release_conn()
    except Exception:
        # A request may have reached Apple. Never log the exception or retry here.
        return Outcome.UNCERTAIN
    if status in {201, 202}:
        return Outcome.ACCEPTED
    if status in {404, 410}:
        return Outcome.EXPIRED
    if status == 429:
        return Outcome.RATE_LIMITED
    if status == 408 or status >= 500 or 200 <= status < 300:
        return Outcome.UNCERTAIN
    return Outcome.REJECTED
