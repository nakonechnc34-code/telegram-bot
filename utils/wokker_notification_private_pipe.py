"""Offline private token handoff primitive; not an application sender or provider."""
import asyncio
from enum import Enum
from pathlib import Path
import re
import sys


class Handoff(Enum):
    CHILD_ACK = "child_ack"
    UNKNOWN = "unknown"


def bind_private_pipe(entrypoint, *, deadline=8):
    """Bind a fixed, trusted child script before any recipient is selected.

    CHILD_ACK is an IPC acknowledgement, not Firebase acceptance or delivery.
    Caller must invoke only after trusted admission transaction commits.
    """
    entrypoint=Path(entrypoint)
    if not entrypoint.is_absolute() or not entrypoint.is_file() or entrypoint.is_symlink():
        raise ValueError("Expected fixed trusted script")
    if isinstance(deadline,bool) or not isinstance(deadline,(float,int)) or not 0<deadline<=8:
        raise ValueError("Invalid handoff deadline")
    argv=(sys.executable,"-I",str(entrypoint))

    async def stop(proc):
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(),timeout=0.5)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                await proc.wait()

    async def handoff(token):
        if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_:.-]{20,4096}",token):
            return Handoff.UNKNOWN
        try:
            proc=await asyncio.create_subprocess_exec(*argv,stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,
                env={},cwd="/",close_fds=True)
        except OSError:
            return Handoff.UNKNOWN
        try:
            await asyncio.wait_for(proc.communicate(token.encode("ascii")+b"\n"),timeout=deadline)
            return Handoff.CHILD_ACK if proc.returncode==0 else Handoff.UNKNOWN
        except asyncio.CancelledError:
            await asyncio.shield(stop(proc))
            raise  # Durable recovery treats a lost result as unknown, never retry.
        except Exception:
            await stop(proc)
            return Handoff.UNKNOWN
    return handoff
