"""Low-priority, non-root sandbox test against synthetic local HTML only."""
import os
from pathlib import Path
import secrets
import signal
import subprocess as sp
import time

def interrupt(*_):raise SystemExit(2)

def main():
    signal.signal(signal.SIGTERM,interrupt)
    if os.getuid()==0:return 2
    os.nice(10)
    path=Path(os.environ["PREFLIGHT_DIR"])
    if path.is_symlink() or path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077:return 2
    env={k:os.environ[k] for k in ("PATH","HOME","LANG","PLAYWRIGHT_BROWSERS_PATH") if k in os.environ}
    env["DISPLAY"]=":91"
    env["XAUTHORITY"]=str(path/"Xauthority")
    auth=path/"Xauthority";auth.touch(mode=0o600)
    sp.run(["xauth","-f",str(auth),"add",":91",".",secrets.token_hex(16)],env=env,check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    xvfb=sp.Popen(["Xvfb",":91","-screen","0","1280x900x24","-nolisten","tcp","-auth",str(auth)],env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
    try:
        for _ in range(30):
            if xvfb.poll() is not None:return 2
            if sp.run(["xdpyinfo"],env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0:break
            time.sleep(.2)
        else:return 2
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(str(path/"synthetic-profile"),headless=False,
                chromium_sandbox=True,accept_downloads=False,viewport={"width":1280,"height":900},env=env)
            try:
                ctx.route("**/*",lambda route:route.abort())
                page=ctx.pages[0] if ctx.pages else ctx.new_page()
                page.set_content("<html><body>"+ "".join("<article><h2>Fixture "+str(i)+"</h2><p>Test only</p></article>" for i in range(100))+"</body></html>")
                if page.locator("article").count()!=100:return 2
                page.wait_for_timeout(2000)
            finally:ctx.close()
        return 0
    finally:
        if xvfb.poll() is None:
            xvfb.terminate()
            try:xvfb.wait(timeout=2)
            except sp.TimeoutExpired:xvfb.kill();xvfb.wait()


if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception:raise SystemExit(2)
