"""Opt-in, one-shot browser resource test. No network, Vendor session or Telegram."""
import asyncio
import json
import logging
import os
from pathlib import Path
import signal
import tempfile
from uuid import UUID

LOG=logging.getLogger(__name__)
MIB=1024*1024
UID=10001
GID=10001
ROOT=Path(__file__).resolve().parents[1]
CGROUP=Path("/sys/fs/cgroup")
FAILURE_REASONS={11:"root_rejected",12:"profile_permissions",13:"display_auth_failed",
                 14:"display_process_failed",15:"display_unready",16:"driver_import_failed",
                 17:"sandbox_rejected",18:"display_connection_failed",19:"browser_dependency_missing",
                 20:"browser_launch_failed",21:"fixture_failed",22:"other_child_failure",23:"firefox_sandbox_not_verified",24:"firefox_diagnostics_navigation_failed",25:"firefox_diagnostics_table_missing",26:"firefox_diagnostics_read_failed",27:"firefox_kernel_isolation_not_verified",28:"firefox_kernel_diagnostics_missing",
                 29:"firefox_content_process_not_found",30:"firefox_user_namespace_not_isolated",
                 31:"firefox_network_namespace_not_isolated",32:"firefox_ipc_namespace_not_isolated",
                 33:"firefox_chroot_not_verified",34:"firefox_thread_filter_not_verified",
                 35:"firefox_content_credentials_not_verified",36:"firefox_build_revision_not_verified",37:"firefox_content_executable_not_verified"}

def child_reason(rc):
    return "passed" if rc==0 else FAILURE_REASONS.get(rc,"unknown_child_exit")


def run_id(env=os.environ):
    if env.get("WOKKER_VENDOR_LOCAL_PREFLIGHT_ENABLED")!="1":return None
    raw=env.get("WOKKER_VENDOR_LOCAL_PREFLIGHT_RUN_ID","")
    try:return raw if str(UUID(raw))==raw else None
    except (ValueError,TypeError):return None


def read_memory(root=CGROUP):
    for limit_name,use_name in (("memory.max","memory.current"),("memory/memory.limit_in_bytes","memory/memory.usage_in_bytes")):
        try:
            limit=int((root/limit_name).read_text().strip())
            used=int((root/use_name).read_text().strip())
            if 256*MIB<=limit<=64*1024*MIB and 0<=used<=limit:return limit,used
        except (ValueError,OSError):pass
    return None


def limit_for_browser(limit,used):
    # Existing app retains at least 256 MiB and 30% of total. Require 384 MiB
    # room under that guard even before a browser is launched.
    cap=min(limit-256*MIB,int(limit*0.70))
    return cap if cap-used>=384*MIB else None


def mark_once(run,root=Path("/data/wokker-vendor-preflight")):
    if root.is_symlink():return False
    root.mkdir(mode=0o700,parents=False,exist_ok=True)
    if root.is_symlink() or not root.is_dir() or root.stat().st_mode & 0o077:return False
    path=root/(run+".started")
    flags=os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,"O_NOFOLLOW",0)
    try:fd=os.open(path,flags,0o600)
    except FileExistsError:return False
    with os.fdopen(fd,"w") as f:f.write("one-shot\n")
    return True


async def stop_process(p):
    if p.returncode is not None:return
    try:os.killpg(p.pid,signal.SIGTERM)
    except ProcessLookupError:return
    try:await asyncio.wait_for(p.wait(),timeout=3)
    except asyncio.TimeoutError:
        try:os.killpg(p.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        await p.wait()


async def run():
    ident=run_id()
    if not ident:return
    try:
        # Keep server startup independent; wait until app has warmed.
        await asyncio.sleep(10)
        before=read_memory()
        if not before or limit_for_browser(*before) is None:
            LOG.warning("Vendor local preflight: insufficient_or_unknown_memory")
            return
        if not mark_once(ident):
            LOG.info("Vendor local preflight: already_attempted_or_invalid_marker")
            return
        limit,used=before
        cap=limit_for_browser(limit,used)
        peak=used
        with tempfile.TemporaryDirectory(prefix="vendor-browser-preflight-") as directory:
            os.chown(directory,UID,GID);os.chmod(directory,0o700)
            env={"PATH":os.environ["PATH"],"HOME":directory,"LANG":"C.UTF-8",
                 "PLAYWRIGHT_BROWSERS_PATH":"/ms-playwright","PREFLIGHT_DIR":directory}
            # No production secrets/database/Telegram credentials reach Chromium.
            p=await asyncio.create_subprocess_exec("python",str(ROOT/"scripts/vendor_browser_preflight.py"),
               env=env,user=UID,group=GID,extra_groups=[],start_new_session=True,
               stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
            reason="timeout"
            try:
                for _ in range(160):
                    sample=read_memory()
                    if sample is None or sample[0]!=limit:
                        reason="memory_unknown";break
                    peak=max(peak,sample[1])
                    if sample[1]>=cap:
                        reason="memory_guard";break
                    if p.returncode is not None:
                        reason=child_reason(p.returncode);break
                    await asyncio.sleep(.25)
            finally:await stop_process(p)
            LOG.info("Vendor local preflight: %s limit_mib=%d baseline_mib=%d peak_mib=%d",reason,limit//MIB,used//MIB,peak//MIB)
    except asyncio.CancelledError:raise
    except Exception:LOG.warning("Vendor local preflight: unavailable")
