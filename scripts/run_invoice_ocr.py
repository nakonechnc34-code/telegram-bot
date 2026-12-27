"""Dedicated Linux service; no webhook registration or shared WOKKER app."""
import argparse
import asyncio
from contextlib import contextmanager
import fcntl
import json
import logging
import os
import re
import ssl
import stat
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from routes.telegram_invoice_ocr import PREFIX, create_app
from utils.telegram_invoice_ocr import Config, Telegram


LOCK = "/run/wokker-invoice-ocr/instance.lock"


def expected_url(env):
    raw = env.get("WOKKER_INVOICE_OCR_EXPECTED_WEBHOOK", "")
    url = urlsplit(raw)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.password is not None or url.port not in (None, 443, 8443)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,250}[a-z0-9]", url.hostname)
            or "." not in url.hostname or url.path != PREFIX + "/telegram"
            or url.query or url.fragment or not raw.isascii()):
        raise ValueError
    return raw


def classify_webhook(info, expected):
    if (type(info) is not dict or type(info.get("url")) is not str
            or type(info.get("pending_update_count")) is not int
            or info["pending_update_count"] < 0):
        raise ValueError
    url = info["url"]
    return {
        "webhook": "absent" if not url else "expected" if url == expected else "different",
        "pending_updates": info["pending_update_count"],
        "recent_delivery_error_reported": type(info.get("last_error_date")) is int,
        "exclusive_ingress_proved": False,
    }


async def preflight(env):
    # This command only reads identity and webhook status; no update consumption,
    # no registration, no listener, no remote owner/chat resolution.
    config = Config.from_env({**env, "WOKKER_INVOICE_OCR_ENABLED": "1",
                              "WOKKER_INVOICE_OCR_INBOUND": "verified_webhook"})
    if config is None:
        raise ValueError
    expected = expected_url(env)
    timeout = aiohttp.ClientTimeout(total=12, connect=5)
    async with aiohttp.ClientSession(timeout=timeout, trust_env=False,
                                     cookie_jar=aiohttp.DummyCookieJar()) as session:
        transport = Telegram(config, session)
        await transport.verify()
        return classify_webhook(await transport.call("getWebhookInfo"), expected)


def tls_context(cert, key):
    if not cert or not key or not os.path.isabs(cert) or not os.path.isabs(key):
        raise ValueError
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key, password=lambda: "")
    return context


@contextmanager
def singleton(lock=LOCK):
    # Provision the parent directory for one dedicated non-root service user,
    # mode 0700. No data other than this empty runtime lock is stored.
    parent = os.stat(os.path.dirname(lock), follow_symlinks=False)
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid()
            or stat.S_IMODE(parent.st_mode) != 0o700):
        raise ValueError
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise ValueError
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def serve(app, tls, *, host=None, port=None, sock=None):
    # Do not log request URLs, headers, body or exception traces. TLS is
    # terminated by this process, never inferred from reverse-proxy headers.
    web.run_app(app, host=host, port=port, sock=sock, ssl_context=tls,
                access_log=None, print=None, reuse_port=False, shutdown_timeout=5)


def main(argv=None):
    args = argparse.ArgumentParser(description="WOKKER private invoice OCR")
    args.add_argument("--preflight", action="store_true")
    options = args.parse_args(argv)
    # This CLI is deliberately standalone. No Sentry/HTTP instrumentation.
    # Fixed failure message only; a Bot API exception may contain a token URL.
    logging.disable(logging.CRITICAL)
    env = os.environ
    try:
        if options.preflight:
            print(json.dumps(asyncio.run(preflight(env)), ensure_ascii=True))
            return 0
        if env.get("WOKKER_INVOICE_OCR_ENABLED") != "1":
            print("invoice OCR is OFF; no listener")
            return 0
        if (Config.from_env(env) is None
                or env.get("WOKKER_INVOICE_OCR_SERVICE") != "exclusive_direct_tls_v1"
                or os.getuid() == 0):
            raise ValueError
        expected = urlsplit(expected_url(env))
        port = expected.port or 443
        host = env.get("WOKKER_INVOICE_OCR_BIND", "127.0.0.1")
        if host not in ("127.0.0.1", "0.0.0.0"):
            raise ValueError
        tls = tls_context(env.get("WOKKER_INVOICE_OCR_TLS_CERT_FILE"),
                          env.get("WOKKER_INVOICE_OCR_TLS_KEY_FILE"))
        with singleton():
            serve(create_app(), tls, host=host, port=port)
        return 0
    except Exception:
        print("invoice OCR preflight/start failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
