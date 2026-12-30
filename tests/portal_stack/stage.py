"""Build only a private context. Never patch the checkout or start app.main()."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "deploy/vps13"))
import kit

base_stage = kit.stage
PINS = {
    922: "a872c65c26eca2e96c7e49f984bca02e044af767",
    927: "6aae4d8df8b695dc71fb1456bbf0d9aaa06367a5",
    929: "599fd37f75fff944693d86d4c9b5a6f731b42cd7",
}


def pinned(number, path):
    return kit.run("git", "-C", ROOT, "show", f"{PINS[number]}:{path}").decode()


def replace(file, old, new):
    data = file.read_text()
    if data.count(old) != 1:
        raise RuntimeError("incompatible fixture " + file.name)
    file.write_text(data.replace(old, new))


def stage(dest):
    base_stage(dest)
    shutil.copyfile(ROOT / "app.py", dest / "app.py")
    for name in ("mobile.py", "prepare.py", "bench.py"):
        shutil.copyfile(HERE / name, dest / name)
    for number in ("023", "041", "044", "045", "046", "051"):
        path = next((ROOT / "database").glob(number + "_sales_*.sql"))
        shutil.copyfile(path, dest / "database" / path.name)
    model = "tests/labs/sales_read_model/compact_projection.py"
    if pinned(922, model) != pinned(927, model):
        raise RuntimeError("compact model drift")
    (dest / "compact.py").write_text(pinned(922, model))
    # #927 and #929 target a clone. Bind the same PG17/owner gates to the one
    # disposable #930 database so the collector and the reader see the same rows.
    for number, path, target in (
        (929, "tests/sales_portal_lab/projection-setup.sql", "setup.sql"),
        (927, "tests/labs/sales_history_fence/fence-fixture.sql", "fence.sql"),
    ):
        sql = pinned(number, path)
        if "wokker_sales_fence_lab" not in sql:
            raise RuntimeError("unexpected lab database")
        (dest / target).write_text(sql.replace("wokker_sales_fence_lab", "wokker_iiko_kernel_fixture"))
    (dest / "projection.py").write_text(pinned(929, "tests/sales_portal_lab/projection.py"))
    (dest / "utils/sales_overview_bridge.py").write_text(pinned(929, "utils/sales_overview_bridge.py"))
    replace(dest / "seed.py", "generate_series(1,62)", "generate_series(1,180)")
    replace(dest / "services.py", 'if action == "schema":',
            'if action == "stack":\n            import prepare as stack_fixture\n            stack_fixture.seed(cur)\n        elif action == "schema":')
    replace(dest / "reader.py", "        await stop.wait()",
            "        import mobile\n        async with mobile.site(pool):\n            await stop.wait()")

    # Reuse the cookie-only TLS perimeter from #938 around the actual app router.
    portal = dest / "portal.py"
    replace(portal, '"/api/portal/sales/home-preview",',
            '"/api/portal/sales/home-preview", "/api/portal/sales/plans", "/api/portal/sales/rating",')
    text = portal.read_text()
    start, pools = text.index("    app = web.Application("), text.index("    async def pools(")
    ready, tls = text.index("    async def ready("), text.index("    tls = ssl.SSLContext(")
    portal.write_text(text[:start] + """
    import app as entry
    from utils.portal_sales_mount import mount_fixture_reader
    app = entry.app
    mount_fixture_reader(app, read_overview)
    app.middlewares.insert(0, boundary)
    app.cleanup_ctx.clear()
    app.on_shutdown.clear()
    app.on_cleanup.clear()
    app.on_cleanup.append(app.cleanup_ctx._on_cleanup)
""" + text[pools:ready] + "    app.cleanup_ctx.append(pools)\n" + text[tls:])
    replace(portal, "ThreadedConnectionPool(0, 20,", "ThreadedConnectionPool(4, 20,")
    # Keep session, origin, role and mobile-only checks in the portal. The
    # baseline invokes the original handler on the exact same HTTPS listener.
    routes = dest / "routes/portal_sales.py"
    replace(routes, "        return await reader(request, user)\n\n    async def android_user", """        import mobile
        if not mobile.BASELINE.exists():
            return await mobile.forward(request, user)
        return await reader(request, user)

    async def android_user""")
    replace(routes, 'request.app.get(OVERVIEW_READER) if request.path == API + "/overview" else None',
            "None  # mobile reports go through the private site or the reference renderer")
