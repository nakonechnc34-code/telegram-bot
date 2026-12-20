"""Verify transport without Apple, real credentials, or queue."""
import base64
import json

import http_ece
import pytest
import urllib3
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from utils.ios_news_transport import MARKER, Outcome, build_vapid, new_pool, send_once


def _encode(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _pub(key):
    return _encode(key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    ))


SUBJECT = "mailto:wokker-notify@example.test"
ENDPOINT = "https://web.push.apple.com/synthetic"
AUTH = b"f" * 16


@pytest.fixture
def keys():
    server = ec.generate_private_key(ec.SECP256R1())
    device = ec.generate_private_key(ec.SECP256R1())
    pem = server.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())
    vapid = build_vapid(pem, _pub(server), SUBJECT)
    assert vapid is not None
    return vapid, device, pem, _pub(server)


class Response:
    def __init__(self, value):
        self.status = value
        self.closed = self.released = False

    def close(self):
        self.closed = True

    def release_conn(self):
        self.released = True


class Pool:
    def __init__(self, value=201):
        self.value = value
        self.calls = []
        self.response = None

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if self.value is None:
            raise TimeoutError("app-specific packet or authentication info")
        self.response = Response(self.value)
        return self.response


def test_secure_pool_defaults_without_network():
    pool = new_pool()
    ctx = pool.connection_pool_kw["ssl_context"]
    assert isinstance(pool, urllib3.PoolManager)
    assert ctx.check_hostname and ctx.verify_mode.name == "CERT_REQUIRED"
    pool.clear()


def test_single_encrypted_attempt_bound_to_apple_and_without_details(keys):
    vapid, device, _, pub = keys
    pool = Pool()
    assert send_once(pool, vapid, SUBJECT, ENDPOINT, _pub(device), _encode(AUTH)) is Outcome.ACCEPTED
    assert len(pool.calls) == 1
    method, url, options = pool.calls[0]
    assert (method, url) == ("POST", ENDPOINT)
    assert options["redirect"] is options["retries"] is options["preload_content"] is False
    assert options["timeout"].connect_timeout == 3
    assert options["timeout"].read_timeout == 5
    assert options["headers"]["Content-Encoding"] == "aes128gcm"
    assert options["headers"]["TTL"] == "900"
    encrypted = options["body"]
    assert MARKER not in encrypted
    assert http_ece.decrypt(encrypted, private_key=device, auth_secret=AUTH, version="aes128gcm") == MARKER
    authorization = {k.lower(): v for k, v in options["headers"].items()}["authorization"]
    token = authorization.split("t=", 1)[1].split(",", 1)[0].strip()
    assert authorization.endswith("k=" + pub)
    decoded = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "==="))
    assert decoded["aud"] == "https://web.push.apple.com" and decoded["sub"] == SUBJECT
    assert pool.response.closed and pool.response.released


@pytest.mark.parametrize("status,expected", [
    (202, Outcome.ACCEPTED), (307, Outcome.REJECTED), (403, Outcome.REJECTED),
    (404, Outcome.EXPIRED), (410, Outcome.EXPIRED), (429, Outcome.RATE_LIMITED),
    (408, Outcome.UNCERTAIN), (503, Outcome.UNCERTAIN), (None, Outcome.UNCERTAIN),
])
def test_failure_never_retries(keys, status, expected):
    vapid, device, _, _ = keys
    pool = Pool(status)
    assert send_once(pool, vapid, SUBJECT, ENDPOINT, _pub(device), _encode(AUTH)) is expected
    assert len(pool.calls) == 1


@pytest.mark.parametrize("url", ["http://web.push.apple.com/a", "https://web.push.apple.com.example.test/a",
                                "https://fake@web.push.apple.com/a", "https://web.push.apple.com:444/a"])
def test_disallowed_destination_has_no_http_calls(keys, url):
    vapid, device, _, _ = keys
    pool = Pool()
    assert send_once(pool, vapid, SUBJECT, url, _pub(device), _encode(AUTH)) is Outcome.INVALID
    assert pool.calls == []


def test_invalid_keys_and_vapid_config_fail_closed(keys):
    vapid, device, pem, pub = keys
    assert build_vapid(pem, _pub(device), SUBJECT) is None
    assert build_vapid(b"not-a-key", pub, SUBJECT) is None
    assert build_vapid(pem, pub, "https://example.test") is None
    pool = Pool()
    assert send_once(pool, vapid, SUBJECT, ENDPOINT, _pub(device), "invalid") is Outcome.INVALID
    assert pool.calls == []
