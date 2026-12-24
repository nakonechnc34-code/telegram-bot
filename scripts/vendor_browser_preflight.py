"""Low-priority, non-root sandbox test against synthetic local HTML only."""
import os
import re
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

# Read Firefox's own about:support diagnostics. Do not treat successful
# startup alone as evidence of sandboxing; fail closed on missing values.
SANDBOX_FLAGS=("has-seccomp-bpf","has-seccomp-tsync","has-user-namespaces",
               "can-sandbox-content","can-sandbox-media")
def firefox_sandbox_ok(rows):
    if not isinstance(rows,dict):return False
    if any(rows.get(k)!="true" for k in SANDBOX_FLAGS):return False
    try:
        configured=int(rows["content-sandbox-level"])
        effective=int(rows["effective-content-sandbox-level"])
    except (KeyError,ValueError,TypeError):return False
    return configured>=4 and effective>=configured

def firefox_sandbox_state(ctx):
    page=ctx.pages[0] if ctx.pages else ctx.new_page()
    try:
        page.goto("about:support",wait_until="commit",timeout=8000)
    except Exception:return None,24
    try:
        page.locator('#sandbox-tbody th[data-l10n-id="effective-content-sandbox-level"]').wait_for(state="attached",timeout=10000)
    except Exception:return None,25
    rows=page.locator("#sandbox-tbody tr").evaluate_all("""rows => rows.map(r => {
        const h=r.querySelector("th[data-l10n-id]"),d=r.querySelector("td");
        return h && d ? [h.getAttribute("data-l10n-id"),d.textContent.trim()] : null;
    }).filter(Boolean)""")
    out={}
    for k,v in rows:
        if k in out:return None,26
        out[k]=v
    return out,0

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
                ctx=pw.firefox.launch_persistent_context(str(path/"synthetic-profile"),headless=False,
                    accept_downloads=False,viewport={"width":1280,"height":900},env=env,timeout=15000)
            except Exception as exc:return browser_failure_code(exc)
            try:
                ctx.route(re.compile(r"^(?:https?|wss?|ftp)://",re.I),lambda route:route.abort())
                try:
                    state,reason=firefox_sandbox_state(ctx)
                    if reason:return reason
                    if not firefox_sandbox_ok(state):return 23
                except Exception:return 26
                page=ctx.new_page()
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
