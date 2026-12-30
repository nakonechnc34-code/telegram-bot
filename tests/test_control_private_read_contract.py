"""Offline Control boundary witness; no production app/entrypoint or deployment.

Only runs on the explicit disposable Control CI database, after migrations.
The Unix transport and one-shot peer proof are test scaffolding, not a second
production authentication protocol. Existing portal session and Control SQL
remain authoritative. No legacy bearer/standalone login or writer is mounted.
"""
import asyncio
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile

import aiohttp
from aiohttp import web
from PIL import Image
import pytest


DSN = "postgresql://ci:ci@127.0.0.1:5432/control_ci"
REGISTRY = "/api/portal/control/registry"
SUMMARY = "/api/portal/control/report"
META = "/api/control/checks/photos"
PHOTO = "/api/control/checks/report/photo"
PDF = "/api/control/checks/operational/pdf"
PATHS = {REGISTRY, SUMMARY, META, PHOTO, PDF}
PROOF = "X-Control-CI-Peer"


def make_proof(key, nonce, path, cookie, body):
    # Lab-only envelope: binds exact peer request, not permission to act.
    material = json.dumps(["POST", path, cookie, nonce, hashlib.sha256(body).hexdigest()],
                          ensure_ascii=True, separators=(",", ":")).encode()
    return nonce + "." + hmac.new(key, material, hashlib.sha256).hexdigest()


def test_control_private_read_contract(monkeypatch):
    dsn = os.getenv("CONTROL_TEST_DSN")
    if not dsn:
        pytest.skip("Only the disposable migrated Control CI database")
    assert dsn == os.getenv("DATABASE_URL") == DSN, "disposable exact CI DSN required"

    import db
    from config import DB_URL
    from routes import control, portal_control, portal_session

    assert DB_URL == DSN
    # CI runs this file alone. Importing app would instantiate the monolith
    # (background cleanup contexts, other routes); importing route modules is OK.
    assert "app" not in sys.modules
    secret = secrets.token_hex(32)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", secret)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")

    async def run():
        await db.init_async_pool()
        pool = db.get_pool()
        # Explicit test identity check before any fixture mutation.
        assert await pool.fetchval("SELECT current_database()") == "control_ci"
        assert await pool.fetchval("SELECT current_user") == "ci"
        prefix = "private-control-ci-" + secrets.token_hex(5)
        points = [prefix + suffix for suffix in ("-a", "-b", "-closed")]
        roles = {
            "owner": ("Администратор", True, True),
            "hr": ("HR", True, False),
            "tu": ("Территориальный управляющий", False, False),
            "us": ("Управляющий сменой", False, False),
            "guest": ("Тайный гость", False, False),
            "employee": ("Сотрудник", False, False),
        }
        uids = {}
        cookies = {}
        checks = {}
        templates = []
        seeded = False
        # Seed fixtures through committed disposable CI rows; the real synchronous
        # session auth and async data reader must observe the same database.
        try:
            async with pool.acquire() as conn, conn.transaction():
                for index, (role, (position, admin, owner)) in enumerate(roles.items()):
                    uid = 1800000000 + secrets.randbelow(100000000)
                    assert not await conn.fetchval("SELECT EXISTS(SELECT 1 FROM users WHERE user_id=$1)", uid)
                    uids[role] = uid
                    await conn.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,is_super_admin,permissions)
                        VALUES($1,$2,$3,$4,$5,$6,$7::jsonb)""",
                        uid, "Synthetic " + role, prefix + "-" + role, position, admin, owner,
                        json.dumps({"control_access": True} if role != "employee" else {}))
                for key, territory in zip(points, (uids["tu"], uids["owner"], uids["tu"])):
                    await conn.execute("""INSERT INTO restaurants(key,name,force_status,territory_manager_id)
                        VALUES($1,$1,$2,$3)""", key, "closed" if key == points[2] else "open", territory)
                await conn.execute("UPDATE users SET restaurant_key=$1 WHERE user_id=ANY($2::bigint[])",
                                   points[0], list(uids.values()))
                for role, uid in uids.items():
                    cookie = secrets.token_urlsafe(32)
                    cookies[role] = cookie
                    digest = portal_session._session_db_key(cookie, bytes.fromhex(secret))
                    # The synthetic guest's deliberately seeded staff-session key
                    # must still be rejected by the actual staff account policy.
                    await conn.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES($1,$2,NOW())",
                                       digest, uid)
                for category in ("audit", "mystery_guest"):
                    definition = {"title": prefix + "-" + category, "category": category, "sections": [
                        {"title": "CI section", "questions": [{"text": "CI question",
                         "type": "yes_no_na", "weight": 5, "required": True}]}]}
                    tid = await conn.fetchval("""INSERT INTO control_templates(title,created_by)
                        VALUES($1,$2) RETURNING id""", definition["title"], uids["owner"])
                    templates.append(tid)
                    vid = await conn.fetchval("""INSERT INTO control_template_versions(template_id,version,definition)
                        VALUES($1,1,$2::jsonb) RETURNING id""", tid, json.dumps(definition))
                    for key in (points if category == "audit" else points[:1]):
                        actor = uids["guest"] if category == "mystery_guest" else uids["owner"]
                        cid = await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,
                            due_at,completed_at,completed_by,answers,score,guest_id)
                            VALUES($1,$2,$3,NOW(),NOW(),$3,$4::jsonb,100,$5) RETURNING id""",
                            key, vid, actor,
                            json.dumps({"0:0":{"value":"yes","comment":"Synthetic private evidence"}}),
                            actor if category == "mystery_guest" else None)
                        checks[(category, key)] = cid
                img = io.BytesIO()
                Image.new("RGB", (32, 24), "orange").save(img, format="PNG")
                raw = img.getvalue()
                guest_check = checks[("mystery_guest", points[0])]
                guest_photo = await conn.fetchval("""INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content)
                    VALUES($1,'0:0',$2,'image/png',$3) RETURNING id""", guest_check, uids["guest"], raw)
            seeded = True

            async def exercise(socket, key, *, restart=False, old_proof=None):
                used = set()

                @web.middleware
                async def private_peer(request, handler):
                    # Only exact read handlers, no writes, no arbitrary route or
                    # query forwarding; never allow Control's legacy token path.
                    if request.method != "POST" or request.path not in PATHS or request.query_string:
                        return web.Response(status=404)
                    if request.headers.getall("X-Wokker-Portal", []) != ["control"]:
                        return web.Response(status=403)
                    proof = request.headers.getall(PROOF, [])
                    cookie = request.headers.get("Cookie", "")
                    if len(proof) != 1 or len(proof[0]) != 97 or len(used) >= 128:
                        return web.Response(status=403)
                    nonce = proof[0].split(".", 1)[0]
                    if (len(nonce) != 32 or nonce in used
                            or not hmac.compare_digest(proof[0], make_proof(key, nonce, request.path, cookie,
                                                                          await request.read()))):
                        return web.Response(status=403)
                    used.add(nonce)
                    return await handler(request)

                app = web.Application(middlewares=[private_peer], client_max_size=8192)
                portal_control.register_control(app, Path("frontend"))
                app.router.add_post(META, control.list_check_photos)
                app.router.add_post(PHOTO, control.report_photo)
                app.router.add_post(PDF, control.operational_report)
                assert "app" not in sys.modules
                assert not app.cleanup_ctx and not app.on_shutdown
                runner = web.AppRunner(app, access_log=None)
                await runner.setup()
                try:
                    site = web.UnixSite(runner, str(socket))
                    await site.start()
                    os.chmod(socket, 0o600)
                    assert stat.S_ISSOCK(socket.stat().st_mode)
                    assert stat.S_IMODE(socket.stat().st_mode) == 0o600
                    assert runner.addresses == [str(socket)]
                    assert "app" not in sys.modules
                    connector = aiohttp.UnixConnector(path=str(socket))
                    async with aiohttp.ClientSession(connector=connector,
                                                     cookie_jar=aiohttp.DummyCookieJar()) as client:
                        async def call(role, path, payload, expected=200, *, proof=None,
                                       no_peer=False, marker="control", origin=None, cookie_override=None):
                            cookie = (portal_session.PORTAL_COOKIE_NAME + "=" + cookies[role]
                                      if role is not None else "")
                            if cookie_override is not None:
                                cookie = cookie_override
                            body = json.dumps(payload, separators=(",", ":")).encode()
                            header = proof or make_proof(key, secrets.token_hex(16), path, cookie, body)
                            headers = {"Host": portal_session.PORTAL_HOST,
                                       "Origin": origin or portal_session.PORTAL_ORIGIN,
                                       "Sec-Fetch-Site":"same-origin", "Cookie": cookie,
                                       "Content-Type":"application/json", "X-Wokker-Portal": marker}
                            if not no_peer:
                                headers[PROOF] = header
                            async with client.post("http://unused" + path, data=body, headers=headers,
                                                   allow_redirects=False) as response:
                                data = await response.read()
                                assert response.status == expected, (role, path, response.status, expected)
                                if expected == 200:
                                    assert response.headers["Cache-Control"] == "no-store"
                                return data, dict(response.headers), header

                        ordinary_a = checks[("audit", points[0])]
                        ordinary_b = checks[("audit", points[1])]
                        if restart:
                            await call("owner", REGISTRY, {"mode":"completed","search":prefix}, 403, proof=old_proof)
                            data, _, _ = await call("owner", REGISTRY, {"mode":"completed","search":prefix})
                            assert str(ordinary_a) in {x["id"] for x in json.loads(data)["checks"]}
                            return

                        query = {"mode":"completed", "search":prefix}
                        await call("owner", REGISTRY, query, 403, no_peer=True)
                        await call("owner", REGISTRY, query, 403, marker="legacy")
                        await call(None, REGISTRY, query, 401)
                        await call("owner", REGISTRY, query, 401, origin="https://invalid.example")
                        await call("guest", REGISTRY, query, 401)
                        await call("us", REGISTRY, query, 403)
                        await call("employee", REGISTRY, query, 403)
                        for role in ("owner", "hr", "tu"):
                            data, _, proof = await call(role, REGISTRY, query)
                            ids = {x["id"] for x in json.loads(data)["checks"]}
                            assert ids == ({str(ordinary_a)} if role == "tu" else
                                           {str(ordinary_a), str(ordinary_b)})
                            await call(role, REGISTRY, query, 403, proof=proof)
                        await call("tu", SUMMARY, {"id":str(ordinary_b)}, 404)
                        await call("tu", SUMMARY, {"id":str(guest_check)}, 404)
                        data, _, _ = await call("tu", SUMMARY, {"id":str(ordinary_a)})
                        report = json.loads(data)
                        assert report["check"]["id"] == str(ordinary_a)
                        assert b"Synthetic private evidence" not in data and b"photo_id" not in data
                        # Only privileged desktop portal accounts can obtain
                        # guest photo identity/evidence; no legacy-token fallback.
                        for role in ("owner", "hr"):
                            data, _, _ = await call(role, META, {"id":guest_check})
                            assert json.loads(data)["photos"][0]["uploaded_by"] == uids["guest"]
                            data, headers, _ = await call(role, PHOTO,
                                                         {"id":guest_check,"photo_id":str(guest_photo)})
                            assert Image.open(io.BytesIO(data)).size == (32, 24)
                            assert headers["Content-Type"] == "image/png"
                        for role in ("tu", "us", "guest", "employee"):
                            await call(role, META, {"id":guest_check}, 403)
                            await call(role, PHOTO, {"id":guest_check,"photo_id":str(guest_photo)}, 403)
                            await call(role, PDF, {"id":guest_check}, 403)
                        data, headers, _ = await call("owner", PDF, {"id":ordinary_a})
                        assert data.startswith(b"%PDF-")
                        assert headers["Content-Disposition"].startswith("attachment;")
                        assert headers["Content-Type"] == "application/pdf"
                        await call("owner", PHOTO, {"id":ordinary_a,"photo_id":str(guest_photo)}, 404)
                        await call("owner", "/api/control/login", {}, 404)
                        await call("owner", "/api/control/checks/complete", {}, 404)

                        # Role/territory and central session revocation checked by
                        # actual DB auth and SQL, despite a new valid peer proof.
                        await pool.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key=$2",
                                           uids["owner"], points[0])
                        await call("tu", SUMMARY, {"id":str(ordinary_a)}, 404)
                        await pool.execute("DELETE FROM web_sessions WHERE user_id=$1", uids["hr"])
                        await call("hr", REGISTRY, query, 401)
                        await call("hr", META, {"id":guest_check}, 403)
                        _, _, proof = await call("owner", REGISTRY, query)
                        return proof
                finally:
                    await runner.cleanup()

            with tempfile.TemporaryDirectory(prefix="control-ci-") as directory:
                sock = Path(directory) / "read.sock"
                old_proof = await exercise(sock, secrets.token_bytes(32))
                await exercise(Path(directory) / "restart.sock", secrets.token_bytes(32),
                               restart=True, old_proof=old_proof)
            assert await pool.fetchval("SELECT count(*) FROM control_checks WHERE id=ANY($1::bigint[])",
                                       list(checks.values())) == len(checks)
            assert await pool.fetchval("SELECT count(*) FROM control_sessions WHERE user_id=ANY($1::bigint[])",
                                       list(uids.values())) == 0
            assert "app" not in sys.modules
        finally:
            # Only exact run fixture identifiers; never broad/delete by role.
            if seeded:
                await pool.execute("DELETE FROM control_checks WHERE id=ANY($1::bigint[])", list(checks.values()))
                await pool.execute("DELETE FROM control_template_versions WHERE template_id=ANY($1::bigint[])", templates)
                await pool.execute("DELETE FROM control_templates WHERE id=ANY($1::bigint[])", templates)
                await pool.execute("DELETE FROM web_sessions WHERE user_id=ANY($1::bigint[])", list(uids.values()))
                await pool.execute("DELETE FROM users WHERE user_id=ANY($1::bigint[])", list(uids.values()))
                await pool.execute("DELETE FROM control_guest_identity_history WHERE user_id=ANY($1::bigint[])", list(uids.values()))
                await pool.execute("DELETE FROM restaurants WHERE key=ANY($1::text[])", points)
            await db.close_async_pool()
            db.close_pool()

    asyncio.run(run())
