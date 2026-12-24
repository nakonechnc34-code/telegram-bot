"""Explicit, one-shot kernel capability diagnostic; never opens a browser."""
import asyncio
import logging
import os
from pathlib import Path
import signal
import sys
from uuid import UUID

from utils.vendor_local_preflight import mark_once

LOG = logging.getLogger(__name__)
UID = GID = 10001
ROOT = Path(__file__).resolve().parents[1]
MARKERS = Path("/data/wokker-vendor-kernel-probe")
ENABLE = "WOKKER_VENDOR_KERNEL_PROBE_ENABLED"
RUN_ID = "WOKKER_VENDOR_KERNEL_PROBE_RUN_ID"
TIMEOUT_SECONDS = 3
REASONS = {
    0: "userns_clone_admitted_and_distinct",
    11: "nonroot_zero_caps_required",
    12: "userns_clone_unsupported",
    13: "userns_clone_denied",
    14: "userns_clone_resource_limit",
    15: "userns_clone_unverified",
    16: "userns_clone_other_error",
}


def run_id(env=None):
    if env is None:
        env = os.environ
    if env.get(ENABLE) != "1":
        return None
    raw = env.get(RUN_ID, "")
    try:
        return raw if str(UUID(raw)) == raw else None
    except (ValueError, TypeError, AttributeError):
        return None


def child_reason(rc):
    return REASONS.get(rc, "userns_clone_unverified")


async def run_child():
    # The existing Docker image already provisions collector:10001.
    # Select that unprivileged identity from the launch process; the
    # diagnostic never maps or changes its UID/GID.
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-B", str(ROOT / "scripts/vendor_kernel_probe.py"),
        env={"LANG": "C.UTF-8"}, user=UID, group=GID, extra_groups=[],
        start_new_session=True, close_fds=True,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        return child_reason(await asyncio.wait_for(proc.wait(), TIMEOUT_SECONDS))
    except asyncio.TimeoutError:
        return "userns_clone_timeout"
    finally:
        if proc.returncode is None:
            # Kill the whole bounded diagnostic group, including a possible
            # clone child. No unrelated or live browser process is touched.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                LOG.warning("Vendor kernel probe: process_exit_unverified")


async def run():
    ident = run_id()
    if not ident:
        return
    try:
        await asyncio.sleep(10)
        if not mark_once(ident, MARKERS):
            LOG.info("Vendor kernel probe: already_attempted_or_invalid_marker")
            return
        LOG.info("Vendor kernel probe: %s", await run_child())
    except asyncio.CancelledError:
        raise
    except Exception:
        LOG.warning("Vendor kernel probe: unavailable")
