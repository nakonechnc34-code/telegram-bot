"""Loopback-only reverse snapshot transport fixture (no production entry point).

The durable WOKKER receiver owns review state. A source receipt acknowledges
only a snapshot transfer, not a notification. No source/browser/provider API
or auto-startup integration is present in this module.
"""
from dataclasses import dataclass
import hashlib
import hmac
import http.client
import json
import re
import ssl
from uuid import UUID

VERSION = "wokker-reverse-snapshot-v1"
GET_PATH = "/reverse-snapshot"
ACK_PATH = "/reverse-snapshot/ack"
MAX_BODY = 256 * 1024
ACK_BODY = b'{"state":"acknowledged"}'
EMPTY_BODY = b'{"state":"empty"}'
HASH = re.compile(r"[0-9a-f]{64}")
HOST = "127.0.0.1"


class PullError(RuntimeError):
    """Fixed error categories only; never carry snapshot contents."""


class PeerConflict(PullError):
    """Exact authenticated staging HTTP409 with its fixed empty body."""
    def __init__(self):super().__init__("invalid_response")


def _pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate key")
        value[key] = item
    return value


def _reject_constant(_):
    raise ValueError("nonfinite")


def decode(raw, limit=MAX_BODY):
    if type(raw) is not bytes or not 1 <= len(raw) <= limit:
        raise PullError("invalid_body")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                          parse_constant=_reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise PullError("invalid_body") from None


def encode(value):
    # JSON serialization itself never logs its contents.
    try:
        raw = json.dumps(value, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":"), allow_nan=False).encode("ascii")
    except (TypeError, ValueError, RecursionError):
        raise PullError("invalid_body") from None
    if not 1 <= len(raw) <= MAX_BODY:
        raise PullError("invalid_body")
    return raw


def _pins(pins):
    if type(pins) is not tuple or len(pins) != 3:
        raise PullError("invalid_pins")
    try:
        if any(type(x) is not str or str(UUID(x)) != x for x in pins):
            raise ValueError
    except (TypeError, ValueError, AttributeError):
        raise PullError("invalid_pins") from None
    return pins


def envelope(pins, observation):
    g, b, m = _pins(pins)
    if type(observation) is not dict:
        raise PullError("invalid_observation")
    return encode({"version": VERSION, "generation": g, "binding": b,
                   "mapping": m, "observation": observation})


@dataclass(frozen=True)
class Snapshot:
    pins: tuple
    observation: dict
    digest: str


def parse(raw, expected_pins):
    expected_pins = _pins(expected_pins)
    value = decode(raw)
    if (type(value) is not dict
            or set(value) != {"version", "generation", "binding", "mapping", "observation"}
            or value["version"] != VERSION
            or type(value["observation"]) is not dict):
        raise PullError("invalid_envelope")
    if _pins((value["generation"], value["binding"], value["mapping"])) != expected_pins:
        raise PullError("pin_mismatch")
    # Canonical representation prevents ambiguity in the transfer receipt.
    if not hmac.compare_digest(raw, encode(value)):
        raise PullError("noncanonical_body")
    return Snapshot(expected_pins, value["observation"], hashlib.sha256(raw).hexdigest())


class FixtureClient:
    """Direct HTTPS only; loopback fixed even if fixtures are misconfigured."""

    def __init__(self, port, context):
        if (type(port) is not int or not 1 <= port <= 65535
                or not isinstance(context, ssl.SSLContext)
                or context.protocol != ssl.PROTOCOL_TLS_CLIENT
                or context.verify_mode != ssl.CERT_REQUIRED
                or not context.check_hostname
                or context.minimum_version < ssl.TLSVersion.TLSv1_2
                or context.keylog_filename is not None):
            raise PullError("invalid_tls_config")
        self.port = port
        self.context = context

    def _call(self, method, path, body=None, max_body=MAX_BODY):
        headers = {"Accept": "application/json", "Connection": "close",
                   "Host": f"{HOST}:{self.port}"}
        if body is not None:
            headers.update({"Content-Type": "application/json", "Content-Length": str(len(body))})
        conn = http.client.HTTPSConnection(HOST, self.port, context=self.context, timeout=4)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            seen = {}
            for name, value in response.getheaders():
                name = name.lower()
                if name in seen:
                    raise PullError("invalid_response")
                seen[name] = value
            length = seen.get("content-length", "")
            if (response.status != 200 or seen.get("content-type") != "application/json"
                    or "transfer-encoding" in seen or not re.fullmatch(r"[1-9][0-9]{0,5}", length)
                    or int(length) > max_body):
                raise PullError("invalid_response")
            raw = response.read(int(length)+1)
            if len(raw) != int(length):
                raise PullError("invalid_response")
            return raw
        except PullError:
            raise
        except (OSError, ValueError, http.client.HTTPException):
            raise PullError("transport_unconfirmed") from None
        finally:
            conn.close()

    def snapshot(self):
        raw = self._call("GET", GET_PATH)
        return None if raw == EMPTY_BODY else raw

    def acknowledge(self, digest):
        if type(digest) is not str or not HASH.fullmatch(digest):
            raise PullError("invalid_digest")
        raw = self._call("POST", ACK_PATH, encode({"sha256": digest}), max_body=128)
        if raw != ACK_BODY:
            raise PullError("ack_unconfirmed")


def pull_once(client, pins, accept):
    """GET -> validate -> committed ingest -> exact digest ACK; no blind loop.

    accept is the internal committed receiver, never a provider send. The
    current adapter must enforce live ownership, binding, mapping, scope and
    authorization. No config means no socket/receiver call. A failed ACK leaves
    a receipt uncertain, and only the identical current snapshot can be
    acknowledged through a separately invoked replay.
    """
    if client is None or pins is None:
        return {"state": "disabled"}
    pins = _pins(pins)
    if not isinstance(client, FixtureClient) or not callable(accept):
        raise PullError("invalid_fixture")
    raw = client.snapshot()
    if raw is None:
        return {"state": "empty"}
    snapshot = parse(raw, pins)
    try:
        result = accept(snapshot.observation, snapshot.pins)
    except Exception:
        raise PullError("ingest_unconfirmed") from None
    if result != {"state": "accepted"}:
        raise PullError("ingest_unconfirmed")
    # DB context exit/commit happens before accept returns. No ACK if commit
    # fails or result is not the fixed receiver receipt.
    client.acknowledge(snapshot.digest)
    return {"state": "accepted"}
