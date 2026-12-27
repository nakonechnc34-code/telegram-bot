"""Explicitly gated HTTPS routes for the owner-only OCR prototype."""
import asyncio
from contextlib import suppress
import hmac
import re

import aiohttp
from aiohttp import web

from utils.telegram_invoice_ocr import (
    Config, InvoiceOCR, Telegram, bounded_read, parse_json,
)

PREFIX = "/internal/invoice-ocr/v1"
KEY = web.AppKey("telegram_invoice_ocr", InvoiceOCR)
ROUTES = web.RouteTableDef()


def reply(body, status=200):
    return web.json_response(body, status=status, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    })


def authorized(req, secret, name, prefix=""):
    values = req.headers.getall(name, [])
    # Do not accept client-supplied forwarding headers as TLS evidence. A
    # trusted edge arrangement must be verified before an actual installation.
    return (req.secure and not req.query_string and len(values) == 1
            and values[0].isascii() and len(values[0]) <= 160
            and hmac.compare_digest(values[0], prefix + secret))


async def body(req, maximum):
    if (req.content_type != "application/json" or
            req.headers.get("Content-Encoding", "identity") != "identity" or
            (req.content_length is not None and req.content_length > maximum)):
        raise ValueError
    raw = await asyncio.wait_for(bounded_read(req.content, maximum), timeout=5)
    obj = parse_json(raw)
    if type(obj) is not dict:
        raise ValueError
    return obj


def ids(obj):
    for k in ("id", "lease"):
        if type(obj.get(k)) is not str or not re.fullmatch(r"[a-f0-9]{32}", obj[k]):
            raise ValueError
    return obj["id"], obj["lease"]


@ROUTES.post(PREFIX + "/telegram")
async def telegram_update(req):
    service = req.app[KEY]
    if not authorized(req, service.config.webhook, "X-Telegram-Bot-Api-Secret-Token"):
        return reply({"error": "forbidden"}, 403)
    try:
        update = await body(req, 65536)
    except (ValueError, TypeError, RecursionError, asyncio.TimeoutError):
        return reply({"error": "invalid"}, 400)
    # Acknowledge and ignore unrelated chats. Never acknowledge a result
    # as a successful send; service is responsible for at-most-once handling.
    await service.update(update)
    return reply({"ok": True})


def worker_auth(req):
    service = req.app[KEY]
    return authorized(req, service.config.worker, "Authorization", "Bearer ")


@ROUTES.post(PREFIX + "/poll")
async def poll(req):
    if not worker_auth(req):
        return reply({"error": "forbidden"}, 403)
    try:
        if await body(req, 128) != {}:
            raise ValueError
    except (ValueError, TypeError, RecursionError, asyncio.TimeoutError):
        return reply({"error": "invalid"}, 400)
    return reply(await req.app[KEY].poll())


@ROUTES.post(PREFIX + "/ack")
async def ack(req):
    if not worker_auth(req):
        return reply({"error": "forbidden"}, 403)
    try:
        obj = await body(req, 4096)
        if set(obj) != {"id", "lease", "result"}:
            raise ValueError
        ok = await req.app[KEY].ack(*ids(obj), obj["result"])
    except (ValueError, TypeError, RecursionError, asyncio.TimeoutError):
        return reply({"error": "invalid"}, 400)
    return reply({"accepted": True}) if ok else reply({"error": "stale"}, 409)


@ROUTES.post(PREFIX + "/fail")
async def fail(req):
    if not worker_auth(req):
        return reply({"error": "forbidden"}, 403)
    try:
        obj = await body(req, 512)
        if set(obj) != {"id", "lease", "retryable"} or type(obj["retryable"]) is not bool:
            raise ValueError
        ok = await req.app[KEY].fail(*ids(obj), obj["retryable"])
    except (ValueError, TypeError, RecursionError, asyncio.TimeoutError):
        return reply({"error": "invalid"}, 400)
    return reply({"accepted": True}) if ok else reply({"error": "stale"}, 409)


def install(app, *, telegram_factory=Telegram):
    config = Config.from_env()
    if config is None:
        return False

    async def lifetime(application):
        # No network request at startup; identity verified before actual input.
        timeout = aiohttp.ClientTimeout(total=12, connect=5)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False, cookie_jar=aiohttp.DummyCookieJar()) as session:
            service = InvoiceOCR(config, telegram_factory(config, session))
            application[KEY] = service
            task = asyncio.create_task(service.reap())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                service.close()

    app.add_routes(ROUTES)
    app.cleanup_ctx.append(lifetime)
    return True

def create_app():
    """Standalone only. Not mounted in WOKKER main, no automatic listener."""
    app = web.Application(client_max_size=65536)
    install(app)
    return app
