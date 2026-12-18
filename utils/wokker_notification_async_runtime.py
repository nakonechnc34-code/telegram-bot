"""Asyncpg runner for canonical durable state-machine SQL; no startup registration."""
import asyncio
from dataclasses import dataclass

from utils import wokker_notification_delivery as durable
from utils.wokker_notification_contract import Event,Kind,claim_recipient,event_enabled

_ALLOWED={durable.acquire,durable.authorize_send,durable.finish,durable.stage,durable.recover_expired,claim_recipient}


class _SingleStatement:
    """Adapt only a fixed SQL-producing transition, never external input SQL."""
    def __init__(self,rows=()):
        self.statement=None
        self.rowcount=0  # Recovery count is not consumed by the async supervisor.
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


@dataclass(frozen=True)
class StagePage:
    event_id: int | None
    next_account: int | None
    staged: int


def _positive(value):
    return type(value) is int and 0<value<2**63


async def stage_async_page(pool,*,after_event=0,resume_event=None,after_account=0,limit=10,enabled=False):
    """Select/claim/stage one bounded page. Caller's durable supervisor owns cursors.

    To rotate fairly, save next_account per event and pass that event back as
    resume_event on its next turn. Transaction rollback never leaves a claim
    without its paired delivery. No token, provider request or app wiring.
    """
    if enabled is not True:
        return StagePage(None,None,0)
    if (not (type(after_event) is int and (after_event==0 or _positive(after_event)))
        or not (resume_event is None or _positive(resume_event))
        or not (type(after_account) is int and (after_account==0 or _positive(after_account)))
        or (resume_event is None and after_account!=0)
        or type(limit) is not int or not 1<=limit<=20):
        raise ValueError("Invalid bounded staging scope")
    from utils import wokker_notification_authorization as policy
    sources=sorted(kind.value for kind in policy.KINDS if event_enabled(kind))
    if not sources:
        return StagePage(None,None,0)
    async with pool.acquire() as conn,conn.transaction():
        row=await conn.fetchrow("""SELECT id,kind,occurrence,restaurant_key
            FROM wokker_notification_outbox WHERE created_at>now()-interval '2 days'
              AND kind IN ('schedule.published','order.submitted','news.published')
              AND kind=ANY($1::text[]) AND (($2::bigint IS NULL AND id>$3) OR id=$2)
            ORDER BY id LIMIT 1 FOR SHARE""",sources,resume_event,after_event,timeout=2)
        if row is None:
            return StagePage(None,None,0)
        event_id=row["id"]
        try:
            event=Event(Kind(row["kind"]),row["occurrence"],row["restaurant_key"])
        except (ValueError,TypeError):
            return StagePage(event_id,None,0)
        if event.kind==Kind.ORDER_SUBMITTED:
            rows=await conn.fetch("""SELECT u.user_id FROM restaurants r JOIN users u ON u.user_id=r.territory_manager_id
                                     WHERE r.key=$1 AND u.user_id>$2""",event.restaurant_key,after_account,timeout=2)
        elif event.restaurant_key:
            rows=await conn.fetch("""SELECT user_id FROM users WHERE restaurant_key=$1 AND user_id>$2
                                     AND login IS NOT NULL AND COALESCE(is_fired,FALSE)=FALSE
                                     ORDER BY user_id LIMIT $3""",event.restaurant_key,after_account,limit+1,timeout=2)
        else:
            rows=await conn.fetch("""SELECT user_id FROM users WHERE user_id>$1
                                     AND login IS NOT NULL AND COALESCE(is_fired,FALSE)=FALSE
                                     ORDER BY user_id LIMIT $2""",after_account,limit+1,timeout=2)
        staged=0
        for row in rows[:limit]:
            uid=row["user_id"]
            if (await policy.approved_registration(conn,event,uid)
                    and await _transition(conn,claim_recipient,event_id,uid)):
                if not await _transition(conn,durable.stage,event_id,uid):
                    raise RuntimeError("Notification staging rolled back")
                staged+=1
    return StagePage(event_id,rows[limit-1]["user_id"] if len(rows)>limit else None,staged)
