"""Privacy-preserving HTTP request diagnostics."""
import time
import logging
from aiohttp import web

logger = logging.getLogger(__name__)


@web.middleware
async def request_logging_middleware(request, handler):
    """Log the registered route template, status and duration, never request data."""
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
            resource = getattr(getattr(request.match_info, "route", None), "resource", None)
            template = getattr(resource, "canonical", None) or "<unmatched>"
            logger.info(
                "%s %-40s %s %.3fs",
                request.method,
                template,
                status,
                time.monotonic() - start,
            )
