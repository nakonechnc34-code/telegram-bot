"""Low-priority, non-root sandbox test against synthetic local HTML only."""
import os
import re
from urllib.parse import quote
from pathlib import Path
from importlib.metadata import version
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
    return configured==6 and effective>=configured

def firefox_sandbox_state(page):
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

# This version-specific attestation is tied to Playwright 1.66.1, Firefox
# 162.0.1 (browser revision 1589; Mozilla source ce6adfe35a9021167733ceda961c17a59df8928b).
# SandboxLaunch::Configure uses user/net/IPC namespaces, not CLONE_NEWNS.
# SandboxLaunch::StartChrootServer sets root and cwd to the empty, deleted
# /proc/<helper-pid>/fdinfo directory. Do not equate container mount namespace
# inheritance with a missing Firefox sandbox. Check the actual chroot.
NAMESPACES=("user","net","ipc")
CHROOT_RE=re.compile(r"/proc/[1-9][0-9]*/fdinfo \(deleted\)")

def proc_status(path):
    return dict(line.split(":",1) for line in path.read_text().splitlines() if ":" in line)

def thread_reason(parent,child,uid,gid):
    try:
        # All identity slots and usable capability sets must be unprivileged,
        # not just EUID/CapEff of the process leader.
        if ([int(v) for v in child["Uid"].split()]!=[uid]*4
                or [int(v) for v in child["Gid"].split()]!=[gid]*4
                or any(int(child[k].strip(),16)!=0 for k in ("CapEff","CapPrm","CapInh","CapAmb"))):
            return 35
        baseline=int(parent["Seccomp_filters"])
        if (baseline<0 or int(child["NoNewPrivs"])!=1 or int(child["Seccomp"])!=2
                or int(child["Seccomp_filters"])<=baseline):
            return 34
    except (KeyError,ValueError,TypeError,IndexError):return 28
    return 0

def namespace_reason(parent_ns,child_ns):
    for ns,code in zip(NAMESPACES,(30,31,32)):
        try:
            a,b=parent_ns[ns],child_ns[ns]
            if not all(re.fullmatch(rf"{ns}:\[[0-9]+\]",p) for p in (a,b)):return 28
            if a==b:return code
        except (KeyError,TypeError):return 28
    return 0

def content_isolation_reason(parent,child,uid,gid,parent_ns,child_ns,root,cwd,threads):
    reason=thread_reason(parent,child,uid,gid) or namespace_reason(parent_ns,child_ns)
    if reason:return reason
    if not isinstance(root,str) or not CHROOT_RE.fullmatch(root) or cwd!=root:return 33
    if not threads:return 28
    for thread in threads:
        reason=thread_reason(parent,thread,uid,gid)
        if reason:return reason
    return 0

def is_firefox_content(raw,executable):
    """Recognize exact argv and pinned Linux forkserver process titles."""
    if not isinstance(raw,bytes) or not raw or len(raw)>16384:return False
    tokens=[x for x in raw.split(b"\0") if x]
    # Pinned ForkServer::ForkedChildProcessInit calls SetProcessTitle,
    # writing the space-separated argv into a single string. A "." after
    # a nul is a documented setproctitle compatibility sentinel.
    if len(tokens)==2 and tokens[-1]==b".":tokens=tokens[:1]
    if len(tokens)==1:tokens=tokens[0].split(b" ")
    if len(tokens)<4:return False
    expected=os.fsencode(str(executable))
    sibling=os.fsencode(str(Path(executable).with_name("firefox-bin")))
    return (tokens[0] in (expected,sibling) and tokens[1]==b"-contentproc"
            and bool(re.fullmatch(rb"[0-9]+",tokens[-2])) and tokens[-1]==b"tab")

def is_pinned_executable(path,executable):
    expected=Path(executable)
    return path in (str(expected.resolve()),str(expected.with_name("firefox-bin").resolve()))

def verify_content_kernel(executable):
    """Only our synthetic descendant renderers; never output PIDs or paths."""
    parent=proc_status(Path("/proc/self/status"))
    parent_ns={k:os.readlink(f"/proc/self/ns/{k}") for k in NAMESPACES}
    candidates=0
    tree=descendant_pids(os.getpid())
    for pid in tree:
        try:
            proc=Path("/proc")/str(pid)
            # Verify direct parent remains in the observed synthetic tree
            # before examining argv. A disappeared/reparented PID is not proof.
            try:child=proc_status(proc/"status")
            except (FileNotFoundError,ProcessLookupError):continue
            if int(child["PPid"]) not in tree|{os.getpid()}:return 28
            args=(proc/"cmdline").read_bytes()
            if not is_firefox_content(args,executable):continue
            candidates+=1
            if not is_pinned_executable(os.readlink(proc/"exe"),executable):return 37
            reason=thread_reason(parent,child,os.getuid(),os.getgid())
            if reason:return reason
            child_ns={k:os.readlink(proc/"ns"/k) for k in NAMESPACES}
            reason=namespace_reason(parent_ns,child_ns)
            if reason:return reason
            # Missing /proc access is an inconclusive result, not a bypass.
            # Do not dereference these links or inspect contents of the chroot.
            root=os.readlink(proc/"root")
            cwd=os.readlink(proc/"cwd")
            tasks=sorted((proc/"task").iterdir())
            if not tasks or len(tasks)>512:return 28
            threads=[proc_status(task/"status") for task in tasks]
            if tasks!=sorted((proc/"task").iterdir()):return 28
            if any(int(th["Tgid"])!=pid for th in threads):return 28
            # Refuse if process identity changed while sampling.
            if ((proc/"cmdline").read_bytes()!=args or
                    not is_pinned_executable(os.readlink(proc/"exe"),executable)):return 28
            reason=content_isolation_reason(parent,child,os.getuid(),os.getgid(),
                                            parent_ns,child_ns,root,cwd,threads)
            if reason:return reason
        except (OSError,ValueError,KeyError,TypeError):return 28
    # A new descendant may contain an unseen renderer; require a stable
    # snapshot, and fail closed instead of sampling an unrelated process.
    if descendant_pids(os.getpid())-tree:return 28
    return 0 if candidates else 29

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
            if (version("playwright")!="1.66.1"
                    or "firefox-1589" not in Path(pw.firefox.executable_path).parts):return 36
            try:
                ctx=pw.firefox.launch_persistent_context(str(path/"synthetic-profile"),headless=False,
                    accept_downloads=False,viewport={"width":1280,"height":900},env=env,timeout=15000,
                    firefox_user_prefs={"security.sandbox.content.level":6,"media.cubeb.sandbox":True})
            except Exception as exc:return browser_failure_code(exc)
            try:
                ctx.route(re.compile(r"^(?:https?|wss?|ftp)://",re.I),lambda route:route.abort())
                # If browser-local diagnostics are accessible, still require
                # all native indicators. If inaccessible, use independent
                # direct kernel evidence from only the synthetic descendants,
                # never change browser-internal access controls.
                try:
                    diag=ctx.pages[0] if ctx.pages else ctx.new_page()
                    state,reason=firefox_sandbox_state(diag)
                    if not reason and not firefox_sandbox_ok(state):return 23
                except Exception:return 26
                page=ctx.new_page()
                html="<html><body>"+ "".join("<article><h2>Fixture "+str(i)+"</h2><p>Test only</p></article>" for i in range(100))+"</body></html>"
                page.goto("data:text/html,"+quote(html),wait_until="domcontentloaded",timeout=8000)
                if page.locator("article").count()!=100:return 21
                diag.close()
                try:
                    reason=verify_content_kernel(Path(pw.firefox.executable_path))
                    if reason:return reason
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
