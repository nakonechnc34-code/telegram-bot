"""Asyncpg runner for canonical durable state-machine SQL; no startup registration."""
import asyncio
from dataclasses import dataclass

from utils import wokker_notification_delivery as durable

_ALLOWED={durable.acquire,durable.authorize_send,durable.finish}


class _SingleStatement:
    """Adapt only a fixed SQL-producing transition, never external input SQL."""
    def __init__(self,rows=()):
        self.statement=None
        self.rows=tuple(rows)

    def execute(self,query,args):
        if self.statement is not None or ";" in query:
            raise ValueError("Expected one canonical transition")
        parts=query.split("%s")
        if len(parts)!=len(args)+1:
            raise ValueError("Invalid canonical statement binding")
        formatted="".join(part+(f"${i+1}" if i<len(args) else "") for i,part in enumerate(parts))
        self.statement=(formatted,args)

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


async def _transition(conn,action,*args,**kwargs):
    if action not in _ALLOWED:
        raise ValueError("Unsupported durable transition")
    capture=_SingleStatement()
    action(capture,*args,**kwargs)
    statement,values=capture.statement
    result=await conn.fetch(statement,*values,timeout=3)
    reader=_SingleStatement(tuple(tuple(row) for row in result))
    output=action(reader,*args,**kwargs)
    assert reader.statement==capture.statement
    return output


@dataclass(frozen=True)
class SendBoundary:
    authorized: int
    outcomes: tuple


async def run_async_leases(pool,event_id,*,authorize,sender,limit=2,enabled=False):
    """Sender invocation only after committed exact admission and send boundary.

    authorize(conn, lease) is an async canonical policy callback, returning
    exactly one eligible token or None. It must lock/recheck entitlement, target
    and live consent in this same short transaction. This module is not
    registered at startup and does not claim that adapter yet exists.
    """
    if enabled is not True:
        return SendBoundary(0,())
    if type(event_id) is not int or not 1<=event_id<2**63 or type(limit) is not int or not 1<=limit<=2:
        raise ValueError("Invalid bounded event scope")
    async with pool.acquire() as conn,conn.transaction():
        leases=await _transition(conn,durable.acquire,limit,event_id=event_id)
    authorized=0
    outcomes=[]
    for lease in leases:
        async with pool.acquire() as conn,conn.transaction():
            token=await asyncio.wait_for(authorize(conn,lease),timeout=3)
            proceed=await _transition(conn,durable.authorize_send,lease,live_authorized=bool(token))
        if not proceed:
            continue
        authorized+=1
        try:
            result=await asyncio.wait_for(sender(token),timeout=8)
            outcome,delay=result.outcome,result.retry_after_seconds
            if (not isinstance(outcome,durable.ProviderOutcome) or (
                outcome is durable.ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION and
                (type(delay) is not int or not 60<=delay<=86400)
            )):
                outcome,delay=durable.ProviderOutcome.UNCERTAIN,None
        except Exception:
            outcome,delay=durable.ProviderOutcome.UNCERTAIN,None
        finally:
            del token
        async with pool.acquire() as conn,conn.transaction():
            outcomes.append(await _transition(conn,durable.finish,lease,outcome,retry_after_seconds=delay or 60))
    return SendBoundary(authorized,tuple(outcomes))
