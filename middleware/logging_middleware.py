"""HTTP diagnostics. Access logs and security/audit events have distinct purposes."""
import hashlib
import hmac
import logging
import secrets
import time
from uuid import uuid4

from aiohttp import web
from aiohttp.web_urldispatcher import DynamicResource, PlainResource, StaticResource

import config

logger = logging.getLogger(__name__)
_REQUEST_ID = getattr(web, "RequestKey", web.AppKey)("wokker_http_log_id", str)
# Correlate repeat requests within a process without publishing an address/user ID.
# This is intentionally not a durable audit identity; security audit/limits are unchanged.
_LOG_KEY = secrets.token_bytes(32)
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"})


def _request_id(request):
    if _REQUEST_ID not in request:
        # Never accept a caller-supplied header or value as a log identifier.
        request[_REQUEST_ID] = uuid4().hex
    return request[_REQUEST_ID]


def _route(request):
    resource = getattr(getattr(getattr(request, "match_info", None), "route", None), "resource", None)
    if type(resource) in (PlainResource, DynamicResource, StaticResource):
        return resource.canonical  # Server-defined template, never the substituted URI.
    return "<unmatched>"


def _method(request):
    return request.method if request.method in _METHODS else "OTHER"


def _ref(kind, value):
    if type(value) not in (str, int) or value == "":
        return "-"
    return hmac.digest(_LOG_KEY, (kind + ":" + str(value)).encode("utf-8"), hashlib.sha256).hex()[:24]


def _error_kind(exc):
    # Fixed categories: exception messages, chained tracebacks and arbitrary
    # exception class names can contain confidential request or database data.
    return ("timeout" if isinstance(exc, TimeoutError) else
            "connection" if isinstance(exc, ConnectionError) else
            "os" if isinstance(exc, OSError) else "internal")


def log_production_failure(request, exc):
    logger.error("http_error id=%s method=%s route=%s kind=%s status=500",
                 _request_id(request), _method(request), _route(request), _error_kind(exc))


def log_production_compression_failure(request, exc):
    # Compression failure preserves the original response; do not log a fake 500.
    logger.warning("http_compression_error id=%s method=%s route=%s kind=%s",
                   _request_id(request), _method(request), _route(request), _error_kind(exc))


@web.middleware
async def request_logging_middleware(request, handler):
    start = time.monotonic()
    status = 500
    try:
        response = await handler(request)
        status = response.status
        return response
    except web.HTTPException as exc:
        status = exc.status
        raise
    finally:
        path = request.path
        if not (path.startswith('/static/') or path in ('/favicon.ico', '/.well-known/assetlinks.json')):
            user = request.get('user')
            user_id = user.get('user_id') if user else None
            duration = time.monotonic() - start
            if config.APP_ENV == "production":
                logger.info("http_request id=%s method=%s route=%s status=%s duration=%.3fs peer_ref=%s user_ref=%s",
                            _request_id(request), _method(request), _route(request), status, duration,
                            _ref("peer", request.remote), _ref("user", user_id))
            else:
                logger.info("%s %-8s %-40s %s %.3fs user=%s",
                            request.remote or '-', request.method, path, status, duration,
                            user_id if user_id is not None else '-')
