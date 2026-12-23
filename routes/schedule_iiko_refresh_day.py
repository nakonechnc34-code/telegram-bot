"""Opt-in selected Moscow day only. Same authorized source, scope, gates and generation."""
import os
from datetime import datetime,time,timedelta
from functools import partial
from uuid import UUID

from psycopg2 import Error as DatabaseError

from db import _run
from routes import schedule_iiko_network as net, schedule_roster as roster
from utils import iiko_roster_sync_store as store
from utils.iiko_roster_arrivals import ScopedEmployee, confirmed_arrivals
from utils.iiko_roster_network import load_network_point
from utils.iiko_roster_pilot import _MOSCOW


class _ChangedScope(Exception):
    """Rollback any publication if the configuration changed during final validation."""


def _gate_config():
    if not (os.getenv("WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED")=="1"
            and os.getenv("WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED")=="1" and net._shared_on()
            and os.getenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED")=="1"
            and os.getenv("WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED")=="1"):
        return None
    try:
        return (UUID(os.environ["WOKKER_IIKO_ROSTER_OPERATION_SCOPE"]),
                UUID(os.environ["WOKKER_IIKO_ACCOUNT_HOLD_SCOPE"]))
    except (KeyError,ValueError):
        return None


def enabled():
    return _gate_config() is not None


def _stored(hit,clock,day,*,stale=False):
    if hit is None or hit.observed_at is None or hit.observed_at.astimezone(_MOSCOW).date()!=day:
        return False
    age=clock-hit.observed_at
    if stale:
        return hit.state=="stale" and bool(hit.facts) and store.FRESH<=age<store.RETENTION
    return hit.state in ("ready","empty") and timedelta(0)<=age<store.FRESH


def _normalized(point,scope,snap,clock):
    """Same verified-arrival rules as service warmup; names/assignments projected only in final DB view."""
    if snap is None or isinstance(snap,net._Waiting):
        return None
    state=snap.state(clock)
    if state not in ("ready","empty"):
        return None
    remote=dict(point.employees)
    mapped=tuple(ScopedEmployee(uid,point.restaurant_key,remote[uid],"worker","position") for uid in scope.allowed_ids)
    arrivals=confirmed_arrivals(now=clock,roster_date=point.date,restaurant_key=point.restaurant_key,
        iiko_organization_id=point.organization_id,fetched_at=snap.fetched_at,complete=True,
        records=snap.rows,employees=mapped,work_type_ids=point.attendance_types,published_shift_user_ids=(),historical=False)
    facts=tuple(store.Fact(a.user_id,a.arrived_at,a.closed_at) for a in arrivals)
    if (state=="empty")!=(not facts):
        return None  # disallowed/incomplete rows never become verified zero
    return store.Result(state,snap.fetched_at,facts,net._source_counts(snap))


async def refresh_day(account,session_key,key,work_date):
    now=net._now()
    gates=_gate_config()
    if gates is None or now.astimezone(_MOSCOW).date()!=work_date:return None
    point=load_network_point(key,now)
    if point is None or point.valid_through is None or point.date!=work_date:return None
    def current():
        clock=net._now()
        return (_gate_config()==gates and clock.astimezone(_MOSCOW).date()==work_date
                and load_network_point(key,clock)==point)
    from utils import iiko_roster_link_read as reviewed
    runtime=account.get("is_super_admin") is True and reviewed.enabled()
    async def view(final=None,read=True):
        return await _run(partial(roster.snapshot_day_view,account,session_key,key,work_date,point,net._now(),
                                  read_snapshot=read,private_only=True,final=final,**({"link_context":True} if runtime else {})))
    try:
        initial=await view()
        if initial is None or not current():return None
        original,viewer,scope,people,hit=initial[:5]
        if not viewer:return None
        link=initial[5] if runtime and len(initial)>5 else None
        if link is not None and link.status=="unavailable":
            return original
        read_point=link.point if link is not None and link.status=="extended" else point
        snap=None;receipt={};fetched=None
        if scope is not None and not _stored(hit,net._now(),work_date):
            # One existing private operation, never a request per employee/hour.
            async def allowed_before_provider():
                if not current():return False
                pre=await view(read=False)
                return (pre is not None and pre[1] and pre[2]==scope and pre[3]==people and pre[0]==original and current())
            if link is not None and link.status=="extended":
                # One existing foreground operation for the exact effective membership. Do
                # not send the ordinary static read as a fallback on a failed proof.
                from utils import iiko_effective_transport as transport, iiko_link_base as authority
                base=authority.current(key,net._now())
                if base is None or base.point!=point:return original
                evidence=transport.EffectiveScope(base,read_point,scope.allowed_ids,link.revision)
                async def revalidate():
                    if not current() or not reviewed.enabled():return None
                    pre=await view(read=False)
                    if (pre is None or not pre[1] or pre[2]!=scope or pre[3]!=people or pre[0]!=original
                            or len(pre)<6 or pre[5]!=link or not current()):return None
                    return evidence
                async def effective_reader():
                    return await transport.read_effective_attendance(expected=evidence,resolve=revalidate,clock=net._now)
                snap=await net._snapshot(read_point,scope.allowed_ids,net._now(),scope=scope,receipt=receipt,
                                         require_ticket=True,effective_reader=effective_reader)
            else:
                snap=await net._snapshot(point,scope.allowed_ids,net._now(),scope=scope,receipt=receipt,
                                         require_ticket=True,before_provider=allowed_before_provider)
            if not current():return None
            fetched=_normalized(read_point,scope,snap,net._now())
        # Optional diagnostic read is before, not after, the last locked authorization.
        core=await net.core_counts()
        def finish(payload,viewer,actual,latest_people,latest,cur,latest_link=None):
            if not viewer or not current():return None
            payload["history_available"]=True
            day=payload["day"];clock=net._now()
            if payload["restaurant_key"]!=key or day["date"]!=work_date.isoformat():return None
            if (latest_link!=link or actual!=scope or people!=latest_people or original["day"]!=day
                    or original["restaurant"]!=payload["restaurant"]):
                return payload # changed plan/membership: never attach prior shift indexes
            source="not_requested" if actual is None else "unavailable"
            sample=None;retry=None
            if actual is not None:
                if fetched is not None and _stored(fetched,clock,work_date):
                    ticket=receipt.get("ticket")
                    if ticket:
                        end=datetime.combine(point.valid_through+timedelta(days=1),time.min,tzinfo=_MOSCOW)
                        ok=store.publish(cur,actual,*ticket,fetched.observed_at,end,fetched.facts,
                                         verified_empty=fetched.state=="empty",complete=True,source_counts=fetched.source_counts)
                        if ok:
                            sample=fetched;source="upstream"
                            store.prune(cur,50)
                        else:
                            # A newer writer or expired/invalid generation won. Nothing stale is substituted.
                            latest=store.read(cur,actual,net._now())
                            if _stored(latest,net._now(),work_date):
                                sample=latest;source="shared_cache"
                    elif receipt.get("source")=="local_cache" and not _stored(latest,clock,work_date):
                        sample=fetched;source="local_cache"
                if sample is None and _stored(latest,clock,work_date):
                    sample=latest;source="shared_cache"
                if sample is None:
                    if isinstance(snap,net._Waiting):
                        retry=snap.retry_after_seconds;source="waiting"
                    if _stored(latest,clock,work_date,stale=True):
                        sample=latest
            if not current():raise _ChangedScope()
            if sample is not None and (_stored(sample,net._now(),work_date) or _stored(sample,net._now(),work_date,stale=True)):
                day["attendance"]=net._cached_fact(day,key,latest_people,sample,retry_seconds=retry)
            elif actual is not None:
                day["attendance"]={"version":1,"date":day["date"],"restaurant_key":key,
                                   "state":"waiting" if retry else "unavailable",
                                   **({"retry_after_seconds":retry} if retry else {})}
            counts=sample.source_counts if sample is not None and sample.state!="stale" else None
            day["attendance_coverage"]={"source":source,"configured":len(read_point.employees),
                "eligible":len(actual.allowed_ids) if actual else 0,"upstream_rows":counts[0] if counts else None,
                "upstream_distinct":counts[1] if counts else None,
                "projected":len(sample.facts) if sample is not None and sample.state!="stale" else None}
            if core is not None:day["attendance_core"]=core
            return payload
        return await view(finish)
    except _ChangedScope:
        return None
    except (DatabaseError,ValueError):
        # No remote fallback or previous plan callback after an uncertain authorization.
        raise net.CachedDayUnavailable() from None
