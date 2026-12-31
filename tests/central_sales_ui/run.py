"""Hosted CI only: unchanged original browser UI over #948 synthetic stack."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "portal_stack"))
import run as stack_run

base_stage = stack_run.stage

def browser_stage(dest):
    base_stage(dest)
    # Original UI probes guest home before staff login. Admit only its native
    # no-guest-cookie response, not guest sessions/records/other guest routes.
    p = dest / "portal.py"
    source = p.read_text()
    old = '"/api/portal/session", "/api/portal/logout",'
    assert source.count(old) == 1
    source = source.replace(old, '"/api/control/guest/home", ' + old)
    old = '        result = await handler(request)'
    assert source.count(old) == 1
    source = source.replace(old, '''        if request.path == "/api/control/guest/home" and (
                request.method != "GET" or "wokker_control_resume_mobile" in request.cookies):
            raise web.HTTPNotFound(headers={"Cache-Control": "no-store"})
''' + old)
    p.write_text(source)
    for name in ("sales-mobile.html", "sales-mobile.js", "sales.html", "sales.js",
                 "portal-mobile.html", "portal-pilot.html", "portal-module-launch.js"):
        assert (dest/"frontend"/name).read_bytes() == (
            stack_run.kit.ROOT/"frontend"/name).read_bytes()


class BrowserStack(stack_run.Stack):
    def new(self):
        super().new()
        cert, key = self.keys/"tls.crt", self.keys/"tls.key"
        cert.unlink()
        key.unlink()
        stack_run.kit.run("openssl", "req", "-x509", "-newkey", "rsa:2048",
            "-nodes", "-days", "1", "-subj", "/CN=wokkeruser.ru",
            "-addext", "subjectAltName=DNS:wokkeruser.ru,DNS:localhost,IP:127.0.0.1",
            "-keyout", key, "-out", cert, stderr=sp.DEVNULL)
        cert.chmod(0o444)
        key.chmod(0o444)

    def verify_ui(self):
        before = self.ledger()
        for service, cid in self.ids().items():
            info = json.loads(stack_run.kit.run(*self.docker, "inspect", cid))[0]
            host = info["HostConfig"]
            assert host["NetworkMode"] == "none" and not host["PortBindings"] and not host["Privileged"]
            if service != "db":
                assert host["ReadonlyRootfs"] and "ALL" in host["CapDrop"]
        pid = int(json.loads(stack_run.kit.run(*self.docker, "inspect", self.ids()["portal"]))[0]["State"]["Pid"])
        assert pid > 1
        ns = int(sp.check_output(["sudo", "-n", "stat", "-Lc", "%i", f"/proc/{pid}/ns/net"]))
        assert ns != os.stat("/proc/self/ns/net").st_ino
        sp.run(["sudo", "-n", "nsenter", "--net="+f"/proc/{pid}/ns/net", "--",
                "env", "-i", "PATH=/usr/bin:/bin", "HOME="+os.environ["HOME"],
                "PLAYWRIGHT_BROWSERS_PATH="+os.environ["PLAYWRIGHT_BROWSERS_PATH"],
                sys.executable, HERE/"browser.py", str(os.getuid()), str(os.getgid()),
                self.keys/"tls.crt"], input=(self.keys/"login").read_bytes(),
               check=True, timeout=360)
        assert before == self.ledger()
        print("BROWSER_LEDGER_UNCHANGED_OK", flush=True)


if __name__ == "__main__":
    if (sys.argv[1:] != ["--synthetic-browser"] or not __debug__
            or os.getuid() == 0 or os.getenv("GITHUB_ACTIONS") != "true"):
        raise SystemExit("OFF: disposable hosted CI only")
    os.umask(0o077)
    stack_run.stage = browser_stage
    with tempfile.TemporaryDirectory(prefix="wokker-ui-fixture-") as directory:
        lab = BrowserStack(Path(directory))
        try:
            lab.install()
            lab.verify_ui()
        finally:
            lab.close()
