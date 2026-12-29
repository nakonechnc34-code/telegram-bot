#!/usr/bin/env python3
"""No-auth PostgreSQL TLS reachability probe; never starts a DB session."""
from __future__ import annotations

import hashlib
import ipaddress
import re
import signal
import socket
import ssl
import struct
import sys
import time
from pathlib import Path

PORT = 5432
TIMEOUT = 15
CA_SHA256 = "700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"
SSL_REQUEST = struct.pack("!II", 8, 80877103)
HOST = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\.pooler\.supabase\.com\Z")


class Hold(Exception):
    pass


def tls_context(ca: bytes, digest: str = CA_SHA256) -> ssl.SSLContext:
    if hashlib.sha256(ca).hexdigest() != digest:
        raise Hold("CA_MISMATCH")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=ca.decode("ascii"))
    return ctx


def remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise Hold("TIMEOUT")
    return left


def handshake(address, host: str, ctx: ssl.SSLContext, deadline: float) -> None:
    # Only the standard 8-byte PostgreSQL SSLRequest precedes TLS. No
    # StartupMessage, username, database, password, query or application bytes.
    if not ctx.check_hostname or ctx.verify_mode != ssl.CERT_REQUIRED:
        raise Hold("UNVERIFIED_CONTEXT")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as raw:
        raw.settimeout(remaining(deadline))
        raw.connect(address)
        raw.settimeout(remaining(deadline))
        raw.sendall(SSL_REQUEST)
        raw.settimeout(remaining(deadline))
        if raw.recv(1) != b"S":
            raise Hold("SSL_REQUEST_REJECTED")
        raw.settimeout(remaining(deadline))
        with ctx.wrap_socket(raw, server_hostname=host) as stream:
            # Handshake occurs in wrap_socket, and identity validation is
            # mandatory. Deliberately do not send or receive DB payload.
            if stream.version() not in ("TLSv1.2", "TLSv1.3"):
                raise Hold("TLS_VERSION")
            if not stream.getpeercert():
                raise Hold("TLS_CERT_MISSING")


def resolve_one(host: str):
    try:
        records = socket.getaddrinfo(host, PORT, socket.AF_INET, socket.SOCK_STREAM)
    except socket.gaierror:
        raise Hold("DNS_FAILED") from None
    if not records:
        raise Hold("DNS_FAILED")
    addresses = [record[4] for record in records]
    if any(not ipaddress.ip_address(a[0]).is_global or a[1] != PORT for a in addresses):
        raise Hold("DNS_ADDRESS_UNSAFE")
    # Single connection, no fallback across addresses.
    return addresses[0]


def alarm_handler(_signum, _frame):
    raise Hold("TIMEOUT")


def run(argv: list[str]) -> int:
    if len(argv) != 4 or argv[0] != "--no-auth-tls-only" or argv[2] != "--ca":
        print("HOLD: EXPLICIT_SCOPE_REQUIRED", flush=True)
        return 2
    host = argv[1]
    if not HOST.fullmatch(host):
        print("HOLD: HOST_INVALID", flush=True)
        return 2
    try:
        # CA is public, exact and bounded, not a credential.
        with Path(argv[3]).open("rb") as file:
            ca = file.read(4097)
        if len(ca) > 4096:
            raise Hold("CA_MISMATCH")
        ctx = tls_context(ca)
        deadline = time.monotonic() + TIMEOUT
        signal.signal(signal.SIGALRM, alarm_handler)
        signal.alarm(TIMEOUT)
        try:
            address = resolve_one(host)
            print("DNS_OK", flush=True)
            handshake(address, host, ctx, deadline)
        finally:
            signal.alarm(0)
    except Hold as exc:
        print("HOLD: " + str(exc), flush=True)
        return 1
    except ssl.SSLCertVerificationError:
        print("HOLD: TLS_CERT_VERIFY_FAILED", flush=True)
        return 1
    except ssl.SSLError:
        print("HOLD: TLS_HANDSHAKE_FAILED", flush=True)
        return 1
    except TimeoutError:
        print("HOLD: TIMEOUT", flush=True)
        return 1
    except (OSError, UnicodeError, ValueError):
        print("HOLD: IO_FAILED", flush=True)
        return 1
    print("SOURCE_CLIENT_TLS_HOST_CA_OK_NO_AUTH_NO_QUERY", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
