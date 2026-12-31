"""Adapt the pinned #948 build context, never the application checkout."""
from pathlib import Path
import sys
import textwrap

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tests/portal_stack"))
from stage import kit, replace, stage


def splice(file, start, end, value):
    data = file.read_text()
    left = data.index(start)
    right = data.index(end, left)
    replace(file, data[left:right], value)


def prepare(dest):
    stage(dest)
    for name in ("gate.sql", "collector.sql", "fixture_common.py", "collector_fixture.py"):
        (dest / name).unlink()

    # #928 generates the plans as admin and the observations in the #914
    # writer, in different containers. No #920 HTTP test server or fixed logins.
    seed = dest / "seed.py"
    source = seed.read_text()
    observe = source[source.index("    def observe"):source.index("    for scope in scopes:")]
    splice(seed, "def connect(", "    for n in range(", "def plans(cur):\n")
    replace(seed, "range(first_point, 19)", "range(1, 19)")
    splice(seed, "        scopes.append(", "def create_schema(", "\n\n" + textwrap.dedent(observe) + "\n")
    replace(seed, '\nif __name__ == "__main__":\n    main()', "")
    for path, placeholder in ((seed, "portal_local_only"), (dest / "kernel.sql", "synthetic_writer_only"),
                              (dest / "kernel.sql", "synthetic_reader_only")):
        replace(path, f"LOGIN PASSWORD '{placeholder}'", "NOLOGIN")

    service = dest / "services.py"
    splice(service, "    import fixture_common", '    for role in ("iiko"', """
    seed.create_schema(cur)
    seed.plans(cur)
""")
    replace(service, "ALTER ROLE {} PASSWORD", "ALTER ROLE {} LOGIN PASSWORD")
    splice(service, '                cur.execute("""SELECT count(*),sum(total_amount)',
           '                cur.execute("SELECT count(*) FROM fixture_pin', "")
    splice(service, "    import collector_fixture", '    conn = connect("iiko")', """    from uuid import UUID
    from seed import observe, core
""")
    splice(service, '    cur.execute("SELECT state FROM', "    # Frozen registration.", '''
    cur.execute("""SELECT account, revision, restaurant, mapping, state
                   FROM wokker_iiko_kernel_lab.plan ORDER BY restaurant""")
    plans = cur.fetchall()
    if len(plans) != 18:
        raise RuntimeError("incomplete scope")
    writer = core.Kernel(lambda: connect("iiko"), enabled=True, fixture_only=True)
    for account, revision, key, mapping, state in plans:
        if state == "published":
            continue
        scope = core.Scope(UUID(account), UUID(revision), key, mapping)
        if state != "pending" or writer.run(scope, observe) != "published":
            raise RuntimeError("uncertain publication")
''')

    replace(dest / "reader.py", 'password="synthetic_reader_only"', "password")
    replace(dest / "portal.py", 'host="0.0.0.0", port=8443', 'path="/tmp/portal.sock"')
    replace(dest / "health.py", '    return HTTPSConnection("127.0.0.1", 8443, context=ctx, timeout=4)', '''
    class Local(HTTPSConnection):
        def connect(self):
            raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            raw.settimeout(self.timeout)
            raw.connect("/tmp/portal.sock")
            self.sock = ctx.wrap_socket(raw, server_hostname="localhost")

    return Local("localhost", context=ctx, timeout=10)''')
    # No provider-specific smoke CLI. #948 bench uses only the HTTPS helpers.
    smoke = dest / "smoke.py"
    smoke.write_text(smoke.read_text().split("def login():")[0])
    replace(dest / "Dockerfile", "pip install --no-cache-dir -q -r",
            "pip install --no-cache-dir -q --upgrade pip 'setuptools>=84.1.0' wheel -r")
