"""Real aiohttp wire responses: one content encoding at origin and through a proxy."""
import asyncio
import gzip
import json
from pathlib import Path

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from app import gzip_middleware
from routes import portal_pilot as pilot, portal_session as session


_ASSETS = (
    "/portal-mobile.js?v=workdesk-tiles-2-roster-v7-calendar-notifications-point-map-window-v7-active-gates",
    "/portal-mobile.css",
    "/portal-vitrine-v1.css",
    "/portal-vitrine-v1.css?bundle=1",
    "/portal-desktop-holiday-v1.css",
    "/portal-desktop-holiday-v1.css?bundle=1",
    "/portal-pilot.js",
    "/portal-pilot.css",
    "/mobile",
    "/api/fixture/workspace",
)
_JSON = {"ok": True, "fixture": "Синтетический ответ" * 100}
_HEADER_MATRIX = (
    ("identity", False),
    ("gzip", True),
    ("gzip, deflate, br", True),
    ("deflate", False),
    ("gzip;q=0, deflate", False),
    ("gzip;q=0, *;q=1", False),
    ("GZIP;q=0.5, identity;q=0.1", True),
    ("not-gzip", False),
    ("gzip;q=invalid", False),
    ("gzip;q=1.5", False),
    ("gzip;q=1, gzip;q=0", False),
    ("*;q=0.7", True),
)


def test_portal_assets_and_json_have_exactly_one_wire_encoding(monkeypatch):
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)

    async def scenario():
        origin = web.Application(middlewares=[gzip_middleware])
        assert pilot.register_portal_pilot(origin)

        async def fixture(_):
            return web.json_response(_JSON, headers={"Vary": "Cookie, User-Agent", "Cache-Control": "no-store"})

        original_encoded = gzip.compress(b"already-encoded-fixture-" * 100, mtime=0)

        async def encoded(_):
            return web.Response(body=original_encoded, content_type="text/plain",
                                headers={"Content-Encoding": "gzip", "Vary": "Cookie"})

        origin.router.add_get("/api/fixture/workspace", fixture)
        origin.router.add_get("/api/fixture/encoded", encoded)
        async with TestServer(origin) as upstream, ClientSession(auto_decompress=False, trust_env=False) as transport:
            # Transparent reverse proxy: it deliberately reads wire bytes rather
            # than decompressing, which exposes any hidden second compression.
            proxy = web.Application()

            async def forward(request):
                headers = {"Host": session.PORTAL_HOST,
                           "Accept-Encoding": request.headers.get("Accept-Encoding", "identity")}
                async with transport.get(upstream.make_url(request.rel_url), headers=headers) as reply:
                    payload = await reply.read()
                    forwarded = [(key, value) for key, value in reply.headers.items()
                                 if key.casefold() not in ("content-length", "transfer-encoding", "connection")]
                    return web.Response(status=reply.status, body=payload, headers=forwarded)

            proxy.router.add_get("/{path:.*}", forward)
            async with TestServer(proxy) as edge:
                for destination in (upstream, edge):
                    for path in _ASSETS:
                        reference = None
                        for accept, compressed in _HEADER_MATRIX:
                            async with transport.get(destination.make_url(path), headers={
                                "Host": session.PORTAL_HOST, "Accept-Encoding": accept,
                            }) as reply:
                                assert reply.status == 200, (path, accept, reply.status)
                                wire = await reply.read()
                                assert int(reply.headers["Content-Length"]) == len(wire)
                                assert reply.headers.getall("Content-Encoding", []) == (
                                    ["gzip"] if compressed else []
                                ), (path, accept, reply.headers)
                                assert "accept-encoding" in {v.strip().lower() for v in reply.headers["Vary"].split(",")}
                                body = gzip.decompress(wire) if compressed else wire
                                assert not body.startswith(b"\x1f\x8b"), (path, accept, "double gzip")
                                if reference is None:
                                    reference = body
                                    if path.startswith("/portal-mobile.js"):
                                        real = Path(__file__).resolve().parents[1] / "frontend/portal-mobile.js"
                                        assert body == real.read_bytes()
                                    if path == "/api/fixture/workspace":
                                        assert json.loads(body) == _JSON
                                assert body == reference, (path, accept, "body changed")
                                if path in ("/mobile", "/api/fixture/workspace"):
                                    assert "cookie" in reply.headers["Vary"].lower()
                                if path == "/api/fixture/workspace":
                                    assert "user-agent" in reply.headers["Vary"].lower()
                                    assert reply.headers["Cache-Control"] == "no-store"
                    # Existing Content-Encoding comes from its own provider.
                    # Never recompress or invalidate it at the middleware.
                    async with transport.get(destination.make_url("/api/fixture/encoded"), headers={
                            "Host": session.PORTAL_HOST, "Accept-Encoding": "gzip, deflate"}) as reply:
                        assert await reply.read() == original_encoded
                        assert reply.headers.getall("Content-Encoding") == ["gzip"]
                        assert reply.headers["Vary"] == "Cookie"
    asyncio.run(scenario())
