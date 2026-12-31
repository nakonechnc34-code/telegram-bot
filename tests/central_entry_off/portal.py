"""Synthetic VPS runner only. No imports from app.py, fixture auth handler or Sales service."""
from datetime import date
import logging
import os
from pathlib import Path
import ssl
import sys

from aiohttp import web
import psycopg2

DB = "sales_history_auth_fixture"
PG = "/var/run/postgresql"
KEYS = Path("/keys")


def key(name):
    value = (KEYS / name).read_text().strip()
    if len(value) != 64 or not all(c in "0123456789abcdef" for c in value):
        raise SystemExit("bad fixture key")
    return value


def seed():
    os.environ["DATABASE_URL"] = "unused"
    from utils.security import hash_password

    source = Path("deploy/sales_history_pilot_off/integration/seed.sql").read_text()
    # Use only the auth schema from #954. No export, snapshot or pre-issued cookies.
    auth = source.split("\\connect " + DB + "\n")[1]
    with psycopg2.connect(host=PG, dbname=DB, user="fixture_admin", password=key("admin")) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database(), current_user, current_setting('server_version_num')::int/10000")
            assert cur.fetchone() == (DB, "fixture_admin", 17)
            cur.execute("CREATE ROLE pilot_auth LOGIN NOINHERIT PASSWORD %s", (key("auth"),))
            cur.execute("""
                REVOKE ALL ON DATABASE postgres,template1,sales_history_auth_fixture FROM PUBLIC;
                GRANT CONNECT ON DATABASE sales_history_auth_fixture TO pilot_auth;
            """)
            cur.execute(auth)
            cur.execute("""
                ALTER TABLE users ADD COLUMN password_hash text, ADD COLUMN login_lock boolean;
                GRANT UPDATE(login_lock) ON users TO pilot_auth;
                GRANT INSERT(token,user_id,last_used_at) ON web_sessions TO pilot_auth;
                INSERT INTO users(user_id,login,position,is_super_admin,is_admin,is_fired,permissions)
                    VALUES (95,'second','Owner',true,true,false,'{}');
                UPDATE users SET login='lab'||user_id, password_hash=%s WHERE user_id IN (95,98,99);
            """, (hash_password(key("login")),))
            cur.execute("SELECT count(*) FROM web_sessions")
            assert cur.fetchone() == (0,)


def serve():
    os.environ.update(DATABASE_URL=f"postgresql://pilot_auth:{key('auth')}@/{DB}?host={PG}",
                      WOKKER_PORTAL_SESSION_SECRET=key("session"), WOKKER_PORTAL_PILOT="1",
                      WOKKER_PORTAL_PRIMARY="1")
    import db
    from routes import portal_session as central
    from deploy.central_entry_off import gate

    @web.middleware
    async def private(request, handler):
        status = gate.boundary(request)
        if status:
            return web.Response(status=status, headers=gate.HEADERS)
        return await handler(request)

    async def pools(app):
        await db.init_async_pool()
        try:
            yield
        finally:
            await db.close_async_pool()
            db.close_pool()

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(KEYS / "tls.crt", KEYS / "tls.key")
    ctx.sni_callback = lambda sock, name, ctx: None if name == central.PORTAL_HOST else ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    app = web.Application(client_max_size=2048, middlewares=[private])
    app.cleanup_ctx.append(pools)
    central.register_portal_session_routes(app)
    gate.mount(app, gate.Approval(99, "own", date(2001, 1, 1)))
    assert not any(route.resource.canonical.startswith("/api/sales") for route in app.router.routes())
    os.umask(0o177)
    web.run_app(app, path="/tmp/entry.sock", ssl_context=ctx, access_log=None, print=None)


if __name__ == "__main__":
    if (not __debug__ or os.getenv("ENTRY_FIXTURE") != "1"
            or any(os.getenv(k) for k in ("DATABASE_URL", "WOKKER_PORTAL_SESSION_SECRET", "BOT_TOKEN",
                                          "IIKO_CLOUD_API_KEY", "TELEGRAM_BOT_TOKEN", "ADMIN_PASSWORD"))):
        raise SystemExit("OFF")
    logging.disable(logging.CRITICAL)
    os.environ.update(ADMIN_PASSWORD="unused", RUN_MIGRATIONS="false")
    if os.getuid() == 10004 and sys.argv[1:] == ["seed"]:
        seed()
    elif os.getuid() == 10003 and sys.argv[1:] == ["portal"]:
        serve()
    else:
        raise SystemExit("OFF")
