"""Manually invoked notification batch; not imported by the application."""
import asyncio
from dataclasses import dataclass
import os

from utils import wokker_notification_delivery as durable
from utils.wokker_notification_contract import Kind,claim_recipient,event_enabled

_MAX_ID=9223372036854775807
_FLAG="WOKKER_WORK_NOTIFICATION_MANUAL_BATCH"

@dataclass(frozen=True)
class Batch:
    next_account: int | None
    authorized: int
    provider_outcomes: tuple


def _valid(value):
    return type(value) is int and 0<value<=_MAX_ID


def _select(cur, event, after, cap):
    # Select an indexed slice of users for one event. Devices are read per
    # candidate with session-key joins; no event/device Cartesian scan.
    if event.kind==Kind.ORDER_SUBMITTED:
        cur.execute("""SELECT u.user_id FROM restaurants r JOIN users u ON u.user_id=r.territory_manager_id
                       WHERE r.key=%s AND u.user_id>%s""",(event.restaurant_key,after))
    elif event.kind==Kind.SCHEDULE_PUBLISHED or (event.kind==Kind.NEWS_PUBLISHED and event.restaurant_key):
        cur.execute("""SELECT user_id FROM users WHERE restaurant_key=%s AND user_id>%s
                         AND login IS NOT NULL AND COALESCE(is_fired,FALSE)=FALSE
                         ORDER BY user_id LIMIT %s""",(event.restaurant_key,after,cap))
    elif event.kind in (Kind.NEWS_PUBLISHED,Kind.MEDBOOK_EXPIRED):
        # Domain ACL checks in a bounded primary-key slice. Do not copy
        # HR aliases into SQL or weaken the canonical role check.
        cur.execute("""SELECT user_id FROM users WHERE user_id>%s AND login IS NOT NULL
                         AND COALESCE(is_fired,FALSE)=FALSE ORDER BY user_id LIMIT %s""",(after,cap))
    else:
        return []
    return [row["user_id"] for row in cur.fetchall()]


def _device(cur,user_id,*,with_token=False):
    cur.execute("""SELECT d.session_key,d.token_digest,
                          CASE WHEN %s THEN d.provider_token ELSE NULL END AS provider_token
                   FROM web_sessions s JOIN wokker_native_push_devices d ON d.session_key=s.token
                   WHERE s.user_id=%s AND d.work_consent AND d.expires_at>now()
                   ORDER BY d.token_digest LIMIT 2 FOR SHARE OF d,s""",(with_token,user_id))
    # No reliable registration timestamp on legacy rows. Do not guess.
    rows=cur.fetchall()
    return rows[0] if len(rows)==1 else None


def _one_event(cur, event_id):
    from routes import wokker_work_notifications as policy
    cur.execute("""SELECT id,kind,occurrence,restaurant_key FROM wokker_notification_outbox
                   WHERE id=%s AND created_at>now()-interval '2 days' FOR SHARE""",(event_id,))
    row=cur.fetchone()
    return policy._event(row) if row else None


async def run_once(event_id,*,connection,prepared_sender,after=0,limit=10,env=None):
    """Run one explicitly scoped bounded page; dependency I/O happens out of DB transactions.

    Caller must supply a reviewed connection and a preflighted narrow sender.
    No startup call, live config, retry timer, secrets, or credential loading here.
    """
    env=os.environ if env is None else env
    if env.get(_FLAG)!="1":
        return Batch(None,0,())
    if not (_valid(event_id) and (after==0 or _valid(after)) and type(after) is int
            and type(limit) is int and 1<=limit<=20 and callable(prepared_sender)):
        raise ValueError("Invalid manual notification scope")
    from psycopg2.extras import RealDictCursor
    from routes import wokker_work_notifications as policy

    with connection() as db,db.cursor(cursor_factory=RealDictCursor) as c:
        event=_one_event(c,event_id)
        if not event or not event_enabled(event.kind):
            return Batch(None,0,())
        scan=limit*4
        accounts=_select(c,event,after,scan+1)
        for uid in accounts[:scan]:
            target=_device(c,uid)
            if (target and policy.authorized_staff_device_draft(c,event,uid,target["session_key"])
                    and claim_recipient(c,event_id,uid) and not durable.stage(c,event_id,uid)):
                raise RuntimeError("notification staging failed")

    with connection() as db,db.cursor() as c:
        durable.recover_expired(c,limit,event_id=event_id)
        leases=durable.acquire(c,limit,event_id=event_id)
    outcomes=[]
    authorized=0
    for lease in leases:
        with connection() as db, db.cursor() as state, db.cursor(cursor_factory=RealDictCursor) as c:
            current=_one_event(c,event_id)
            device=_device(c,lease.user_id,with_token=True)
            valid=bool(current and device and policy.authorized_staff_device_draft(
                c,current,lease.user_id,device["session_key"]))
            proceed=durable.authorize_send(state,lease,live_authorized=valid)
        if not proceed:
            continue
        authorized+=1
        try:
            result=await asyncio.wait_for(prepared_sender(device["provider_token"]),timeout=8)
            outcome=result.outcome
            delay=result.retry_after_seconds
            if (not isinstance(outcome,durable.ProviderOutcome) or
                (outcome is durable.ProviderOutcome.EXPLICIT_RETRYABLE_REJECTION and
                 (type(delay) is not int or not 60<=delay<=86400))):
                outcome,delay=durable.ProviderOutcome.UNCERTAIN,None
        except Exception:
            outcome,delay=durable.ProviderOutcome.UNCERTAIN,None
        with connection() as db,db.cursor() as c:
            outcomes.append(durable.finish(c,lease,outcome,retry_after_seconds=delay or 60))
    return Batch(accounts[scan-1] if len(accounts)>scan else None,authorized,tuple(outcomes))
