"""Default-off, one-shot offline Web Core fixture. No external site or live data."""
import asyncio
import importlib.util
import logging
import os
from pathlib import Path
from uuid import UUID
from utils.vendor_local_preflight import mark_once, read_memory, limit_for_browser, stop_process

LOG = logging.getLogger(__name__)
FIXTURE = Path("/opt/wokker-web-core")
FIXED_NODE = Path("/opt/wokker-node/node")
MARKERS = Path("/data/wokker-web-core-probe")
ENABLE = "WOKKER_WEB_CORE_PROBE_ENABLED"
RUN_ID = "WOKKER_WEB_CORE_PROBE_RUN_ID"
MIB = 1024*1024
REASONS = {0:"passed",11:"nonroot_required",12:"fixture_data_failed",
           13:"host_api_present",14:"memory_limit_failed",15:"time_limit_failed",
           16:"recovery_failed",17:"runtime_failure"}

def run_id(env=None):
    if env is None: env=os.environ
    if env.get(ENABLE)!="1": return None
    raw=env.get(RUN_ID,"")
    try: return raw if str(UUID(raw))==raw else None
    except (ValueError,TypeError,AttributeError): return None

def node_path():
    info=importlib.util.find_spec("playwright")
    if info is not None:
        # Preserve the full diagnostic image's existing bundled runtime.
        if not info.origin:raise RuntimeError("bundled_node_unavailable")
        p=Path(info.origin).resolve().parent/"driver"/"node"
        if not p.is_file():raise RuntimeError("bundled_node_unavailable")
        return p
    # Lean image copies only this fixed Node binary from the existing pinned
    # fixture stage. Never resolve a PATH/env-provided interpreter.
    try:
        p=FIXED_NODE
        if (p.is_symlink() or p.parent.is_symlink() or not p.is_file()
            or p.stat().st_uid!=0 or p.stat().st_mode & 0o022
            or p.parent.stat().st_uid!=0 or p.parent.stat().st_mode & 0o022
            or not os.access(p,os.X_OK)):
            raise RuntimeError("fixed_node_unavailable")
        return p
    except OSError:raise RuntimeError("fixed_node_unavailable") from None

async def run():
    ident=run_id()
    if not ident:return
    try:
        await asyncio.sleep(10)
        before=read_memory()
        if not before or limit_for_browser(*before) is None:
            LOG.warning("Web Core probe: insufficient_or_unknown_memory")
            return
        if not mark_once(ident,MARKERS):
            LOG.info("Web Core probe: already_attempted_or_invalid_marker")
            return
        limit,used=before
        cap=limit_for_browser(limit,used); peak=used; reason="timeout"
        p=await asyncio.create_subprocess_exec(
            str(node_path()),"--max-old-space-size=64",str(FIXTURE/"probe.mjs"),
            cwd=str(FIXTURE),env={"LANG":"C.UTF-8"},user=10001,group=10001,
            extra_groups=[],start_new_session=True,close_fds=True,
            stdin=asyncio.subprocess.DEVNULL,stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            for _ in range(32):
                current=read_memory()
                if current is None or current[0]!=limit:
                    reason="memory_unknown";break
                peak=max(peak,current[1])
                if current[1]>=cap:
                    reason="memory_guard";break
                if p.returncode is not None:
                    reason=REASONS.get(p.returncode,"unknown_child_exit");break
                await asyncio.sleep(.25)
        finally:await stop_process(p)
        LOG.info("Web Core probe: %s limit_mib=%d baseline_mib=%d peak_mib=%d",reason,limit//MIB,used//MIB,peak//MIB)
    except asyncio.CancelledError:raise
    except Exception:LOG.warning("Web Core probe: unavailable")

# A distinct one-shot, no changes to the previously consumed generation.
FLOW_ENABLE = "WOKKER_WEB_CORE_FLOW_ENABLED"
FLOW_RUN_ID = "WOKKER_WEB_CORE_FLOW_RUN_ID"
FLOW_MARKERS = Path("/data/wokker-web-core-flow")
def flow_run_id(env=None):
    if env is None:env=os.environ
    if env.get(FLOW_ENABLE)!="1":return None
    raw=env.get(FLOW_RUN_ID,"")
    try:return raw if str(UUID(raw))==raw else None
    except (ValueError,TypeError,AttributeError):return None

async def run_flow():
    import sys
    ident=flow_run_id()
    if not ident:return
    try:
        await asyncio.sleep(10)
        before=read_memory()
        if not before or limit_for_browser(*before) is None:
            LOG.warning("Web Core flow: insufficient_or_unknown_memory")
            return
        if not mark_once(ident,FLOW_MARKERS):
            LOG.info("Web Core flow: already_attempted_or_invalid_marker")
            return
        limit,used=before
        cap=limit_for_browser(limit,used);peak=used;reason="timeout"
        p=await asyncio.create_subprocess_exec(
            sys.executable,"-I","-B",str(FIXTURE/"flow.py"),str(node_path()),
            cwd=str(FIXTURE),env={"LANG":"C.UTF-8","PATH":"/usr/bin:/bin"},
            user=10001,group=10001,extra_groups=[],start_new_session=True,close_fds=True,
            stdin=asyncio.subprocess.DEVNULL,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        try:
            for _ in range(80):
                current=read_memory()
                if current is None or current[0]!=limit:reason="memory_unknown";break
                peak=max(peak,current[1])
                if current[1]>=cap:reason="memory_guard";break
                if p.returncode is not None:reason="passed" if p.returncode==0 else "fixture_failed";break
                await asyncio.sleep(.25)
        finally:await stop_process(p)
        LOG.info("Web Core flow: %s limit_mib=%d baseline_mib=%d peak_mib=%d",reason,limit//MIB,used//MIB,peak//MIB)
    except asyncio.CancelledError:raise
    except Exception:LOG.warning("Web Core flow: unavailable")
