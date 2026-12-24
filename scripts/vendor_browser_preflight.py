"""Low-priority, non-root sandbox test against synthetic local HTML only."""
import os
import re
from urllib.parse import quote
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

# Read only our synthetic process tree. A kernel-observed additional filter
# and separate namespaces are required; inherited container filtering alone
# is not proof of a functioning browser sandbox.
def descendant_pids(root):
    seen={root}
    queue=[root]
    while queue and len(seen)<256:
        pid=queue.pop(0)
        try:
            tasks=list((Path("/proc")/str(pid)/"task").iterdir())
            ids=set()
            for task in tasks:
                try:ids.update(int(x) for x in (task/"children").read_text().split())
                except (FileNotFoundError,ProcessLookupError):continue
        except (FileNotFoundError,ProcessLookupError):continue
        for child in ids-seen:
            seen.add(child);queue.append(child)
    if queue:raise ValueError('synthetic process tree too large')
    return seen-{root}

def proc_status(pid):
    return dict(line.split(":",1) for line in (Path("/proc")/str(pid)/"status").read_text().splitlines() if ":" in line)

def real_content_isolated(parent,child,uid,parent_ns,child_ns):
    try:
        # Own content child, baseline filter count from our launch process.
        # Distinct unprivileged user and mount namespaces, no capabilities,
        # no new privileges and an additional kernel seccomp filter.
        return (int(child["Uid"].split()[1])==uid
                and int(child["CapEff"].strip(),16)==0
                and int(child["NoNewPrivs"])==1
                and int(child["Seccomp"])==2
                and int(child["Seccomp_filters"])>int(parent["Seccomp_filters"])
                and all(parent_ns[k] and child_ns[k] and parent_ns[k]!=child_ns[k]
                        for k in ("user","mnt")))
    except (KeyError,ValueError,TypeError,IndexError):return False

def verify_content_kernel():
    parent=proc_status(os.getpid())
    parent_ns={k:os.readlink(f"/proc/self/ns/{k}") for k in ("user","mnt")}
    candidates=[]
    for pid in descendant_pids(os.getpid()):
        try:
            args=(Path("/proc")/str(pid)/"cmdline").read_bytes().split(bytes([0]))
            if b"-contentproc" not in args or b"tab" not in args:continue
            child=proc_status(pid)
            child_ns={k:os.readlink(f"/proc/{pid}/ns/{k}") for k in ("user","mnt")}
            candidates.append(real_content_isolated(parent,child,os.getuid(),parent_ns,child_ns))
        except (OSError,ValueError):return False
    return bool(candidates) and all(candidates)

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
                    accept_downloads=False,viewport={"width":1280,"height":900},env=env,timeout=15000,
                    firefox_user_prefs={"security.sandbox.content.level":6})
            except Exception as exc:return browser_failure_code(exc)
            try:
                ctx.route(re.compile(r"^(?:https?|wss?|ftp)://",re.I),lambda route:route.abort())
                # If browser-local diagnostics are accessible, still require
                # all native indicators. If inaccessible, use independent
                # direct kernel evidence from only the synthetic descendants,
                # never change browser-internal access controls.
                try:
                    state,reason=firefox_sandbox_state(ctx)
                    if not reason and not firefox_sandbox_ok(state):return 23
                except Exception:return 26
                page=ctx.new_page()
                html="<html><body>"+ "".join("<article><h2>Fixture "+str(i)+"</h2><p>Test only</p></article>" for i in range(100))+"</body></html>"
                page.goto("data:text/html,"+quote(html),wait_until="domcontentloaded",timeout=8000)
                if page.locator("article").count()!=100:return 21
                try:
                    if not verify_content_kernel():return 27
                except (OSError,ValueError):return 28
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
