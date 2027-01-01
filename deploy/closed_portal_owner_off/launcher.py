"""Closed owner-only first portal smoke; never import app.py or run its startup."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import re
import stat
import sys

ROOT = Path(__file__).resolve().parents[2]
# Existing app source, not a second UI.
FRONTEND = ROOT / "frontend"
HOST = "wokkeruser.ru"
ORIGIN = "https://" + HOST
READS = frozenset({"/", "/portal-pilot", "/portal-pilot.css",
    "/portal-pilot.js", "/portal-module-launch.js", "/portal-mobile.webmanifest",
    "/favicon.ico", "/api/portal/desktop/vitrine", "/api/portal/session",
    "/api/portal/workspace",
    "/portal-desktop-holiday-v1.css", "/portal-desktop-holiday-v1.js",
    "/portal-desktop-holiday-v1/tree.webp",
    *("/portal-desktop-holiday-v1/" + x + ".png" for x in
       ("login-fir", "home-fir", "login-gifts", "home-gifts"))})
POSTS = frozenset({"/api/portal/login", "/api/portal/logout"})
ASSET_QUERY = {
    "/portal-pilot.css": {"v=8-compact"},
    "/portal-pilot.js": {"v=13-project-visible-grants"},
    "/favicon.ico": {"v=wokker-winter-1"},
    "/portal-desktop-holiday-v1.css": {"bundle=1"},
}
FLAGS = dict(WOKKER_NATIVE_OWNER_PILOT="1", WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN="0",
    WOKKER_EMPLOYEE_AUTH_POOL_ENABLED="0", WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED="0",
    WOKKER_PORTAL_PILOT="1", WOKKER_PORTAL_PRIMARY="1", RUN_MIGRATIONS="false",
    PYTHON_DOTENV_DISABLED="1", ENV="development",
    DATABASE_URL="postgresql://nobody@/no_legacy_db?host=/nonexistent-wokker-legacy",
    ADMIN_PASSWORD="unused-sentinel-only-not-an-account")

def prepare(secret):
    if not re.fullmatch(r"[a-f0-9]{64}", secret) or len(set(secret)) < 8:
        raise RuntimeError("HOLD invalid isolated session key")
    # Explicit fresh environment. Never inherit provider credentials, push,
    # proxies, PG overrides, prod config, legacy DB, or feature flags.
    os.environ.clear()
    os.environ.update(FLAGS, WOKKER_PORTAL_SESSION_SECRET=secret)
    sys.path.insert(0, str(ROOT))
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    import db
    def denied(*a, **k):
        raise RuntimeError("HOLD legacy DB access prohibited")
    db.get_conn = db.get_pool = db.init_pool = db.init_async_pool = denied

def checked_factory(role, socket, port, dbname):
    import psycopg2
    def connect():
        conn = psycopg2.connect(host=socket, port=port, dbname=dbname,
            user=role, connect_timeout=3, passfile="/dev/null",
            options="-c search_path=pg_catalog -c statement_timeout=5000 -c lock_timeout=1500 -c idle_in_transaction_session_timeout=10000")
        try:
            with conn, conn.cursor() as q:
                q.execute("""SELECT current_user,session_user,current_database(),
                    inet_server_addr() IS NULL AND inet_client_addr() IS NULL,
                    current_setting('server_version_num'),
                    NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit),
                    NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid),
                    NOT has_database_privilege(current_database(),'CREATE,TEMP'),
                    NOT has_schema_privilege('central_pilot','CREATE')
                    FROM pg_roles r WHERE rolname=current_user""")
                if q.fetchone()!= (role,role,dbname,True,"170012",True,True,True,True):
                    raise RuntimeError("HOLD isolated role policy")
        except Exception:
            conn.close()
            raise
        return conn
    return connect

def owner_backend(login_conn, session_conn, owner_uid):
    from utils.native_owner_pilot import NativeOwnerPilot
    if type(owner_uid) is not int or owner_uid <= 0:
        raise RuntimeError("HOLD owner identity")
    class OwnerBound(NativeOwnerPilot):
        def login_user(self, login):
            row=super().login_user(login)
            return row if row and row["user_id"]==owner_uid else None
        def rotate(self, uid, verifier, previous, secret, mobile=False):
            return super().rotate(uid,verifier,previous,secret,False) if uid==owner_uid and not mobile else None
        def session_user(self, key):
            row=super().session_user(key)
            return row if row and (row["user_id"]==owner_uid and row["is_super_admin"] is True
                and row["is_blocked"] is False and row["is_fired"] is False
                and isinstance(row.get("position"),str) and row["position"].strip()
                and row["position"].strip().casefold()!="тайный гость") else None
    return OwnerBound(login_conn,session_conn)

def released_sales_link(connected,mount,user):
    # Existing native desktop resolver returns /sales; mobile/specialist
    # returns /sales/mobile. Both are authorization signals only: closed
    # runtime serves /sales only as authenticated alias to narrow preview.
    if mount is not None and type(connected)is dict and connected.get("sales") in ("/sales","/sales/mobile"):
        if mount.allowed(user,mount.preview.read()):
            return {"sales":connected["sales"]}
    return {}

def build_app(backend, *, sales_mount=None):
    from aiohttp import web
    from routes import portal_pilot as portal
    from routes import portal_session as session
    if not all(os.getenv(k)==v for k,v in FLAGS.items()) or not backend.allowed():
        raise RuntimeError("HOLD pilot policy")
    read_paths, post_paths = READS, POSTS
    if sales_mount is not None:
        from sales_private_mount import OwnerSalesMount, READS as sales_reads, POSTS as sales_posts
        if type(sales_mount) is not OwnerSalesMount:
            raise RuntimeError("HOLD Sales mount")
        sales_mount.preview.read()
        read_paths, post_paths = READS | sales_reads, POSTS | sales_posts
    @web.middleware
    async def exact(request, handler):
        # Unix socket is additionally access-controlled at filesystem level.
        # No proxy-supplied identity, authority, legacy bearer or forged scope.
        if (request.headers.getall("Host",[])!=[HOST]
                or any(k.lower() in {"authorization","forwarded","x-real-ip"}
                       or k.lower().startswith(("x-forwarded-","x-wokker-"))
                       for k in request.headers)
                or request.rel_url.raw_path != request.path
                or request.path not in (read_paths if request.method=="GET" else post_paths if request.method=="POST" else ())
                or (request.query_string and request.query_string not in ASSET_QUERY.get(request.path,()))):
            return web.Response(status=404,headers={"Cache-Control":"no-store"})
        if request.method=="POST" and request.headers.getall("Origin",[])!=[ORIGIN]:
            return web.Response(status=403,headers={"Cache-Control":"no-store"})
        if session.is_mobile_portal_session(request):
            return web.Response(status=401,headers={"Cache-Control":"no-store"})
        try:
            result = await handler(request)
            if request.path=="/api/portal/workspace" and result.status==200:
                # The actual original module/role resolver is executed against
                # only the current native owner projection. No module is open
                # until independent peer and scope authority is proven.
                payload=json.loads(result.body)
                connected=payload.get("connected_modules",{})
                # Preserve actual native resolver and independent Sales scope;
                # default path holds every module exactly as before.
                enabled={}
                if sales_mount is not None:
                    user=await session.get_portal_session_user(request)
                    enabled=released_sales_link(connected,sales_mount,user)
                payload["held_modules"]=sorted(set(connected)-set(enabled))
                payload["connected_modules"]=enabled
                payload["preview_modules"]=[]
                result=web.json_response(payload,headers={"Cache-Control":"no-store"})
            result.headers["Cache-Control"]="no-store"
            return result
        except Exception:
            return web.json_response({"error":"portal_unavailable"},status=503,
                                     headers={"Cache-Control":"no-store"})
    app=web.Application(client_max_size=16*1024,middlewares=[exact])
    if not portal.register_portal_pilot(app,frontend=FRONTEND,owner_pilot=backend,closed_owner_sales_mount=sales_mount is not None):
        raise RuntimeError("HOLD portal registrar")
    async def root(request):
        # Actual desktop page (mobile pilot intentionally not enabled).
        if portal._phone_entry(request):
            return web.Response(status=404,headers={"Cache-Control":"no-store"})
        return portal.primary_portal_page(request)
    async def icon(request):
        return web.Response(body=(FRONTEND/"wokker-winter-favicon.ico").read_bytes(),
                            content_type="image/x-icon")
    async def manifest(request):
        # No service worker: canonical hostname could already have one.
        return web.Response(status=404)
    app.router.add_get("/",root,allow_head=False)
    app.router.add_get("/favicon.ico",icon,allow_head=False)
    app.router.add_get("/portal-mobile.webmanifest",manifest,allow_head=False)
    if sales_mount is not None:sales_mount.mount(app)
    if app.cleanup_ctx or len(app.on_startup)!=1 or "app" in sys.modules:
        raise RuntimeError("HOLD startup context")
    return app

async def serve(app, path):
    from aiohttp import web
    directory=path.parent
    info=directory.stat(follow_symlinks=False)
    if os.getuid()==0 or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700 or path.exists() or path.is_symlink():
        raise RuntimeError("HOLD protected Unix listener")
    os.umask(0o077)
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    socket_identity=None
    try:
        await web.UnixSite(runner,str(path)).start()
        path.chmod(0o600)
        sock=path.stat(follow_symlinks=False)
        if not stat.S_ISSOCK(sock.st_mode) or sock.st_uid!=os.getuid():
            raise RuntimeError("HOLD unexpected listener socket")
        socket_identity=(sock.st_dev,sock.st_ino)
        print("PRIVATE_OWNER_PORTAL_LISTENER_ONLY",flush=True)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        # A timed-off smoke must not leave the exact socket behind. Never
        # unlink a replacement, symlink or unrelated filesystem object.
        try:
            sock=path.stat(follow_symlinks=False)
            if socket_identity and stat.S_ISSOCK(sock.st_mode) and sock.st_uid==os.getuid() and (sock.st_dev,sock.st_ino)==socket_identity:
                path.unlink()
        except FileNotFoundError:
            pass

def main():
    # Deliberately non-runnable production entry at this revision.
    # Native owner authority, private TLS/access and runtime role activation
    # are not yet independently reviewed on the restored target.
    print("HOLD_REAL_OWNER_AUTHORITY_RUNTIME_ROLES_AND_PRIVATE_INGRESS")
    return 78

if __name__=="__main__":
    raise SystemExit(main())
