"""Low-priority, non-root sandbox test against synthetic local HTML only."""
import os
from pathlib import Path
import secrets
import signal
import subprocess as sp
import time

def interrupt(*_):raise SystemExit(2)

# Only fixed failure classes leave the synthetic child. Never emit raw browser
# diagnostics, filesystem paths, environmental data or credentials.
def browser_failure_code(exc):
    msg=str(exc).lower()
    if any(x in msg for x in ("no usable sandbox", "failed to move to new namespace",
            "namespace sandbox", "sandboxing failed", "sandbox is not supported",
            "zygote_host_impl_linux", "suid sandbox helper")):
        return 17
    if any(x in msg for x in ("missing x server", "missing xserver", "cannot open display",
            "failed to open display", "x11 connection rejected")):
        return 18
    if any(x in msg for x in ("error while loading shared libraries", "host system is missing dependencies",
            "cannot open shared object file", "executable doesn't exist")):
        return 19
    return 20

def main():
    signal.signal(signal.SIGTERM,interrupt)
    if os.getuid()==0:return 11
    os.nice(10)
    path=Path(os.environ["PREFLIGHT_DIR"])
    if path.is_symlink() or path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077:return 12
    env={k:os.environ[k] for k in ("PATH","HOME","LANG","PLAYWRIGHT_BROWSERS_PATH") if k in os.environ}
    env["DISPLAY"]=":91"
    env["XAUTHORITY"]=str(path/"Xauthority")
    auth=path/"Xauthority";auth.touch(mode=0o600)
    try:
        sp.run(["xauth","-f",str(auth),"add",":91",".",secrets.token_hex(16)],env=env,check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    except (OSError,sp.SubprocessError):return 13
    try:
        xvfb=sp.Popen(["Xvfb",":91","-screen","0","1280x900x24","-nolisten","tcp","-auth",str(auth)],env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    except OSError:return 14
    try:
        for _ in range(30):
            if xvfb.poll() is not None:return 14
            if sp.run(["xdpyinfo"],env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0:break
            time.sleep(.2)
        else:return 15
        try:from playwright.sync_api import sync_playwright
        except ImportError:return 16
        with sync_playwright() as pw:
            try:
                ctx=pw.chromium.launch_persistent_context(str(path/"synthetic-profile"),headless=False,
                    chromium_sandbox=True,accept_downloads=False,viewport={"width":1280,"height":900},env=env)
            except Exception as exc:return browser_failure_code(exc)
            try:
                ctx.route("**/*",lambda route:route.abort())
                page=ctx.pages[0] if ctx.pages else ctx.new_page()
                page.set_content("<html><body>"+ "".join("<article><h2>Fixture "+str(i)+"</h2><p>Test only</p></article>" for i in range(100))+"</body></html>")
                if page.locator("article").count()!=100:return 21
                page.wait_for_timeout(2000)
            except Exception:return 21
            finally:ctx.close()
        return 0
    finally:
        if xvfb.poll() is None:
            xvfb.terminate()
            try:xvfb.wait(timeout=2)
            except sp.TimeoutExpired:xvfb.kill();xvfb.wait()


if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:raise SystemExit(22)
