"""Build-time overlay only. No checkout edits, live providers or access grants."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tests/portable_off"))
import context
from stage import replace, kit, PINS

PRIVATE = "825fbef6f8a6336895d89b00382fa07f40c13e27"
READER = "b0d2d29fa7890c777cac193dfc4dcb5fefc7844b"


def prepare(path):
    context.prepare(path)
    for name in ("control_peer.py", "control_fixture.py", "control_probe.py"):
        shutil.copyfile(HERE / name, path / name)
    for number in ("008", "009", "014", "016", "027", "028"):
        src = next((ROOT / "database").glob(number + "_control_*.sql"))
        shutil.copyfile(src, path / "database" / src.name)
    for ext in ("html", "css", "js"):
        src = ROOT / "frontend" / ("control-mobile-v3." + ext)
        shutil.copyfile(src, path / "frontend" / src.name)

    # Reuse the two independently pinned peer functions and #939's full ACL
    # checks, without installing either legacy TCP test harness.
    def pinned(sha, name):
        return kit.run("git", "-C", ROOT, "show", f"{sha}:tests/test_control_{name}.py").decode()

    private = pinned(PRIVATE, "private_read_contract")
    reader = pinned(READER, "reader_pg17")
    contract = path / "contract.py"
    contract.write_text(reader[:reader.index("DSN =")] +
                        reader[reader.index("READER ="):reader.index("def test_control_reader_pg17")] +
                        private[private.index("def make_proof"):private.index("def test_control_private")])
    replace(contract, '== "ci"', '== "fixture_admin"')
    replace(contract, '"SET ROLE ci"', '"SET ROLE fixture_admin"')

    # Leave login, same-origin, role, mode and territory decisions in the
    # original handler. Only replace the last database call after these gates.
    replace(path / "routes/portal_control.py",
            """            async with db.get_pool(request.app).acquire() as conn:
                return await reader(conn, user, scope, body)""",
            """            from control_peer import forward
            return await forward(request, user, scope, body)""")
    # Use the existing read-only shell. Never issue an execution cookie.
    context.splice(path / "routes/portal_control_mobile.py", "        nonce, grant = _issue(",
                   "    app.router.add_get(PATH, page)", """
        return _render_shell(frontend, completed_only=kind == "network")

""")
    replace(path / "portal.py", '        "/", "/api/health",',
            '''        "/portal-pilot/control", "/control/reports", "/mobile/control",
        "/control-mobile-v3.js", "/control-mobile-v3.css", "/control-report-v3.css",
        "/api/portal/control/registry", "/api/portal/control/report",
        "/", "/api/health",''')
    desktop(path)
    shutil.copyfile(ROOT / "frontend/control-report-v3.css", path / "frontend/control-report-v3.css")
    replace(path / "Dockerfile", "USER 10004:10004",
            "RUN install -d -o 10005 -g 11005 -m 2750 /ctrl\nUSER 10004:10004")
    with (path / "Dockerfile").open("a") as out:
        print("""
FROM runtime AS control
USER 10005:11005
ENTRYPOINT ["python","-m","control_peer"]
FROM control AS control-a
CMD ["2"]
FROM control AS control-b
CMD ["3"]
""", file=out)


def desktop(path):
    for name in ("control.html", "control.css", "control.js", "control-report-v3.js"):
        shutil.copyfile(ROOT / "frontend" / name, path / "frontend" / name)
    replace(path / "app.py",
            '    return await _handle_html("control.html", _STATIC_FILES_CACHE.setdefault("control.html", {"data": None, "mtime": 0.0}))',
            '    return web.Response(status=404)  # no standalone login')
    replace(path / "frontend/control.html", '<script src="/control-mobile.js"></script>', "")
    replace(path / "portal.py", '        "/portal-pilot/control",',
            '        "/control", "/control.css", "/control.js", "/control-report-v3.js", "/portal-pilot/control",')
    script = path / "frontend/control.js"
    context.splice(script, "async function api(", "let canManageReports", "const api = ordinaryRead;\n")
    replace(script, "\nrestoreControlSession();\n", "\n")
    replace(script, "all:'Все проверки',", "")
    replace(script, "return openCheckRegistry('all',0,'');", "return openCheckRegistry('completed',0,'');")
    replace(script, "offset-100),search)", "offset-50),search)")
    replace(script, "offset+100,search)", "offset+50,search)")
    replace(script, "field.maxLength=200;", "field.maxLength=160;")
    context.splice(script, "  ControlReport.render(target,report,{token:controlPortal?", " }catch(e){if(current())target", """
  rmNode(target,'h2',report.check.title);
  for(const section of report.sections)rmNode(target,'p',section.title+' · '+rmScore(section.score));
""")
    with script.open("a") as out:
        print((HERE / "desktop.js").read_text(), file=out)


if __name__ == "__main__":
    print(PRIVATE, READER, *kit.SOURCES.values(), *PINS.values())
