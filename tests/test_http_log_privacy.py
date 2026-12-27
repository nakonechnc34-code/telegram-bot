"""Isolated logging regressions; no DB, real credentials or outside HTTP."""
import json
import re
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from app import error_middleware, gzip_middleware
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


    async def test_real_http_round_trip_preserves_responses_and_redacts_values(self):
        async def handler(request):
            request["user"] = {"user_id": 321654987 if request.query.get("u") != "other" else 987654321}
            if request.method == "POST":
                raw = await request.text()
                raise type("SYNTHETIC_EXCEPTION_CLASS", (ValueError,), {})(raw)
            return web.Response(text="response-body", headers={"X-Fixture": "kept"})

        async def blocked(request):
            raise web.HTTPForbidden(text="blocked-response", headers={"X-Fixture": "kept"})

        async def redirect(request):
            raise web.HTTPFound(location="/audit/fixture")

        app = web.Application(middlewares=[error_middleware, request_logging_middleware])
        app.router.add_get("/audit/{employee_id}", handler)
        app.router.add_post("/audit/{employee_id}", handler)
        app.router.add_get("/blocked/{employee_id}", blocked)
        app.router.add_get("/redirect", redirect)
        headers = {"Authorization": "Bearer SYNTHETIC_BEARER", "Cookie": "session=SYNTHETIC_COOKIE",
                   "X-Request-ID": "SYNTHETIC_CALLER_ID"}
        with patch("config.APP_ENV", "production"), self.assertLogs("middleware.logging_middleware", level="INFO") as records:
            async with TestClient(TestServer(app, access_log=None)) as client:
                async with client.get("/audit/SYNTHETIC_PATH?q=SYNTHETIC_QUERY", headers=headers) as res:
                    self.assertEqual((res.status, await res.text(), res.headers["X-Fixture"]),
                                     (200, "response-body", "kept"))
                async with client.get("/audit/SYNTHETIC_PATH?u=other", headers=headers) as res:
                    self.assertEqual(res.status, 200)
                async with client.post("/audit/SYNTHETIC_PATH", headers=headers, data="SYNTHETIC_BODY") as res:
                    self.assertEqual(res.status, 500)
                    self.assertEqual(await res.json(), {"error":"internal","detail":"Internal Server Error"})
                async with client.get("/blocked/SYNTHETIC_PATH", headers=headers) as res:
                    self.assertEqual((res.status, await res.text(), res.headers["X-Fixture"]),
                                     (403, "blocked-response", "kept"))
                async with client.get("/redirect", allow_redirects=False) as res:
                    self.assertEqual((res.status, res.headers["Location"]), (302, "/audit/fixture"))
                async with client.get("/SYNTHETIC_UNMATCHED?x=SYNTHETIC_QUERY") as res:
                    self.assertEqual(res.status, 404)
                async with client.put("/audit/SYNTHETIC_PATH") as res:
                    self.assertEqual(res.status, 405)
        messages = "\n".join(records.output)
        for forbidden in ("SYNTHETIC_", "321654987", "987654321", "127.0.0.1", "Traceback"):
            self.assertNotIn(forbidden, messages)
        access = [line for line in records.output if "http_request " in line]
        self.assertEqual(len(access), 7)
        self.assertEqual([int(re.search(r"status=(\d+)", line)[1]) for line in access], [200,200,500,403,302,404,405])
        self.assertEqual(len({re.search(r" id=([a-f0-9]{32}) ", line)[1] for line in access}), 7)
        peer_refs = {re.search(r"peer_ref=([a-f0-9]{24})", line)[1] for line in access}
        self.assertEqual(len(peer_refs), 1)
        user_refs = [re.search(r"user_ref=([a-f0-9]{24}|-)", line)[1] for line in access]
        self.assertEqual(user_refs[0], user_refs[2])
        self.assertNotEqual(user_refs[0], user_refs[1])
        self.assertEqual(user_refs[3:], ["-"]*4)
        self.assertIn("route=/audit/{employee_id}", messages)
        self.assertIn("route=<unmatched>", messages)

    async def test_fixed_error_categories_and_static_skip(self):
        async def fail_as(request):
            cls = {"timeout": TimeoutError, "connection": ConnectionError, "os": OSError,
                   "internal": type("SYNTHETIC_CLASS", (RuntimeError,), {})}[request.match_info["kind"]]
            raise cls("SYNTHETIC_RAW_EXCEPTION")
        app = web.Application(middlewares=[error_middleware, request_logging_middleware])
        app.router.add_get("/failure/{kind}", fail_as)
        app.router.add_get("/static/{name}", ok_fixture)
        app.router.add_get("/favicon.ico", ok_fixture)
        app.router.add_get("/.well-known/assetlinks.json", ok_fixture)
        with patch("config.APP_ENV", "production"):
            async with TestClient(TestServer(app, access_log=None)) as client:
                with self.assertLogs("middleware.logging_middleware", level="INFO") as records:
                    for kind in ("timeout","connection","os","internal"):
                        async with client.get("/failure/" + kind) as res:
                            self.assertEqual(res.status, 500)
                error_lines = [line for line in records.output if "http_error " in line]
                self.assertEqual([re.search(r"kind=(\w+)", line)[1] for line in error_lines],
                                 ["timeout","connection","os","internal"])
                self.assertNotIn("SYNTHETIC", "\n".join(records.output))
                with self.assertNoLogs("middleware.logging_middleware", level="INFO"):
                    for path in ("/static/SYNTHETIC_FILE", "/favicon.ico", "/.well-known/assetlinks.json"):
                        async with client.get(path) as res:
                            self.assertEqual((res.status, await res.text()), (200, "ok"))


    async def test_gzip_failure_preserves_fallback_response_and_only_safe_production_warning(self):
        body = "fixture-fallback-body-" * 100
        async def handler(request):
            return web.Response(text=body, content_type="text/plain", headers={"X-Fixture": "kept"})

        app = web.Application(middlewares=[error_middleware, request_logging_middleware, gzip_middleware])
        app.router.add_get("/compression/{employee_id}", handler)
        headers = {"Accept-Encoding":"gzip", "X-Request-ID":"SYNTHETIC_GZIP_CALLER"}
        async with TestClient(TestServer(app, access_log=None)) as client:
            # Positive control: normal successful compression still works.
            with patch("config.APP_ENV", "production"):
                async with client.get("/compression/fixture", headers=headers) as res:
                    self.assertEqual((res.status, await res.text(), res.headers["X-Fixture"]), (200, body, "kept"))
                    self.assertEqual(res.headers["Content-Encoding"], "gzip")
                    self.assertEqual(res.headers["Vary"], "Accept-Encoding")
            with patch("app.gzip.compress", side_effect=ValueError("SYNTHETIC_GZIP_RAW")):
                for environment in ("production","development"):
                    with patch("config.APP_ENV", environment), self.assertLogs(level="INFO") as records:
                        async with client.get("/compression/SYNTHETIC_GZIP_PATH", headers=headers) as res:
                            self.assertEqual((res.status, await res.text(), res.headers["X-Fixture"]),
                                             (200, body, "kept"))
                            self.assertIsNone(res.headers.get("Content-Encoding"))
                            self.assertEqual(res.headers["Vary"], "Accept-Encoding")
                            self.assertEqual(int(res.headers["Content-Length"]), len(body.encode("utf-8")))
                    messages = "\n".join(records.output)
                    if environment == "production":
                        self.assertIn("http_compression_error ", messages)
                        self.assertIn("route=/compression/{employee_id} kind=internal", messages)
                        self.assertIn("status=200", messages)
                        self.assertNotIn("SYNTHETIC_", messages)
                        ids = re.findall(r" id=([a-f0-9]{32}) ", messages)
                        self.assertEqual(len(ids), 2)
                        self.assertEqual(ids[0], ids[1])
                    else:
                        self.assertIn("Gzip compression failed: SYNTHETIC_GZIP_RAW", messages)
