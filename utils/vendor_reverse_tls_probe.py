"""One-shot synthetic egress diagnostic; never reads Vendor or sends Telegram."""
import asyncio
from datetime import datetime, timezone, timedelta
import ipaddress
import logging
import os
from pathlib import Path
import ssl
import tempfile
from uuid import UUID

from utils.vendor_local_preflight import mark_once

LOG = logging.getLogger(__name__)
MARKERS = Path("/data/wokker-vendor-reverse-tls-probe")
PREFIX = "WOKKER_VENDOR_REVERSE_TLS_PROBE_"
PORT = 8443
REQUEST_PATH = "/transport-preflight"
BODY = b'{"state":"ready","fixture":"wokker-reverse-tls-v1"}'


def config(env=None, now=None):
    e = os.environ if env is None else env
    now = datetime.now(timezone.utc) if now is None else now
    if e.get(PREFIX+"ENABLED") != "1":
        return None
    try:
        ident = e[PREFIX+"RUN_ID"]
        if str(UUID(ident)) != ident:
            return None
        address = ipaddress.IPv4Address(e[PREFIX+"IP"])
        if not address.is_global or address.is_multicast or address.is_reserved:
            return None
        expires = datetime.fromisoformat(e[PREFIX+"UNTIL"])
        if expires.tzinfo is None or not now < expires <= now + timedelta(minutes=15):
            return None
        return ident, str(address), expires
    except (ValueError, KeyError, TypeError):
        return None


def run_id():
    cfg = config()
    return cfg[0] if cfg else None


def client_context(env):
    # Only these three explicitly dedicated secrets are ever materialized.
    fields = [env[PREFIX+name] for name in ("SERVER_CA_PEM", "CLIENT_CERT_PEM", "CLIENT_KEY_PEM")]
    if any(type(x) is not str or not 1 <= len(x) <= 16384 for x in fields):
        raise ValueError("invalid_fixture")
    ca, cert, key = fields
    # A dedicated trust store only; avoid inherited SSLKEYLOGFILE/default CAs.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=ca)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(prefix="wokker-vendor-reverse-tls-") as directory:
        for name, value in (("cert.pem", cert), ("key.pem", key)):
            path = Path(directory)/name
            fd = os.open(path, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w") as stream:
                stream.write(value)
        ctx.load_cert_chain(Path(directory)/"cert.pem", Path(directory)/"key.pem")
    return ctx


async def _exchange(address, ctx, port=PORT):
    writer = None
    try:
        reader, writer = await asyncio.open_connection(address, port, ssl=ctx, server_hostname=address, limit=4096)
        request = f"GET {REQUEST_PATH} HTTP/1.1\r\nHost: {address}:{port}\r\nAccept: application/json\r\nConnection: close\r\n\r\n"
        writer.write(request.encode("ascii"))
        await writer.drain()
        header = await reader.readuntil(b"\r\n\r\n")
        lines = header[:-4].split(b"\r\n")
        if lines[0] not in (b"HTTP/1.0 200 OK", b"HTTP/1.1 200 OK"):
            return False
        headers = {}
        for line in lines[1:]:
            name, sep, value = line.partition(b":")
            name = name.lower()
            if not sep or name in headers:
                return False
            headers[name] = value.strip()
        if (headers.get(b"content-length") != str(len(BODY)).encode("ascii")
            or headers.get(b"content-type") != b"application/json"
            or b"transfer-encoding" in headers):
            return False
        return await reader.readexactly(len(BODY)) == BODY and await reader.read(1) == b""
    finally:
        if writer is not None:
            writer.close()


async def run():
    initial = config()
    if not initial:
        return
    try:
        await asyncio.sleep(10)  # Keep the existing app startup independent.
        if config() != initial:
            return
        ident, address, _ = initial
        if not mark_once(ident, MARKERS):
            LOG.info("Vendor reverse TLS probe: already_attempted_or_invalid_marker")
            return
        ctx = client_context(os.environ)
        if config() != initial:
            return
        ok = await asyncio.wait_for(_exchange(address, ctx), timeout=12)
        LOG.info("Vendor reverse TLS probe: %s", "passed" if ok else "invalid_fixture")
    except asyncio.CancelledError:
        raise
    except Exception:
        # Never log exception, address, certificate, response body or secrets.
        LOG.warning("Vendor reverse TLS probe: unavailable_or_unverified")
