"""Isolated logging regressions; no DB, real credentials or outside HTTP."""
import json
import re
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from app import error_middleware
from middleware.logging_middleware import request_logging_middleware


async def fail_fixture(request):
    raise ValueError("SYNTHETIC_EXCEPTION_DATA")


async def ok_fixture(request):
    return web.Response(text="ok")


async def with_access(request):
    return await request_logging_middleware(request, fail_fixture)


async def make_fixture_request(method, target):
    application = web.Application()
    application.router.add_route("GET", "/audit/{employee_id}", ok_fixture)
    request = make_mocked_request(method, target, headers={
        "Authorization": "Bearer SYNTHETIC_TOKEN",
        "X-Request-ID": "SYNTHETIC_HEADER",
    }).clone(remote="192.0.2.123")
    request._match_info = await application.router.resolve(request)
    request["user"] = {"user_id": 321654987}
    return request


class HttpLogPrivacy(IsolatedAsyncioTestCase):
    async def test_production_correlates_without_exposing_request_or_exception(self):
        request = await make_fixture_request("GET", "/audit/SYNTHETIC_EMPLOYEE?q=SYNTHETIC_QUERY")
        with patch("config.APP_ENV", "production"), self.assertLogs(level="INFO") as records:
            response = await error_middleware(request, with_access)
        self.assertEqual(response.status, 500)
        self.assertEqual(json.loads(response.text), {"error": "internal", "detail": "Internal Server Error"})
        messages = "\n".join(records.output)
        self.assertIn("route=/audit/{employee_id}", messages)
        self.assertIn("kind=internal status=500", messages)
        ids = re.findall(r" id=([a-f0-9]{32}) ", messages)
        self.assertEqual(len(ids), 2)
        self.assertEqual(ids[0], ids[1])
        self.assertRegex(messages, r"peer_ref=[a-f0-9]{24} user_ref=[a-f0-9]{24}")
        for forbidden in ("SYNTHETIC_", "192.0.2.123", "321654987", "Traceback"):
            self.assertNotIn(forbidden, messages)

    async def test_unknown_route_and_method_never_become_log_fields(self):
        request = await make_fixture_request("SYNTHETICMETHOD", "/SYNTHETIC_UNKNOWN")
        with patch("config.APP_ENV", "production"), self.assertLogs(level="INFO") as records:
            response = await error_middleware(request, with_access)
        self.assertEqual(response.status, 500)
        logs = "\n".join(records.output)
        self.assertIn("method=OTHER route=<unmatched>", logs)
        self.assertNotIn("SYNTHETIC", logs)

    async def test_http_status_is_preserved_and_successful_requests_have_distinct_ids(self):
        async def not_found(request):
            raise web.HTTPNotFound()
        logged = []
        with patch("config.APP_ENV", "production"):
            for handler in (not_found, ok_fixture):
                request = await make_fixture_request("GET", "/audit/SYNTHETIC_EMPLOYEE")
                with self.assertLogs(level="INFO") as records:
                    if handler is not_found:
                        with self.assertRaises(web.HTTPNotFound):
                            await request_logging_middleware(request, handler)
                    else:
                        self.assertEqual((await request_logging_middleware(request, handler)).status, 200)
                logged.append(records.output[0])
        self.assertIn("status=404", logged[0])
        self.assertIn("status=200", logged[1])
        self.assertNotEqual(re.search(r" id=(\w+)", logged[0])[1], re.search(r" id=(\w+)", logged[1])[1])
        self.assertEqual(re.search(r"peer_ref=(\w+)", logged[0])[1], re.search(r"peer_ref=(\w+)", logged[1])[1])
        self.assertEqual(re.search(r"user_ref=(\w+)", logged[0])[1], re.search(r"user_ref=(\w+)", logged[1])[1])

    async def test_development_keeps_existing_diagnostics(self):
        request = await make_fixture_request("GET", "/audit/fixture")
        with patch("config.APP_ENV", "development"), self.assertLogs(level="ERROR") as records:
            response = await error_middleware(request, with_access)
        self.assertEqual(json.loads(response.text)["detail"], "SYNTHETIC_EXCEPTION_DATA")
        self.assertIn("SYNTHETIC_EXCEPTION_DATA", "\n".join(records.output))
