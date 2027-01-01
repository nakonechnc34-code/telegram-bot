"""One shared snapshot, immutable approved routes, atomic fanout in local PG.

This rehearsal accepts only FixtureStore and ScriptedMockSender. No actual
source verifier, app startup, production DSN, permission or transport.
"""
from dataclasses import dataclass
from datetime import datetime,timedelta
import os
from uuid import uuid4

from routes.stoplists_draft import validate_plan
from utils.iiko_stoplists_adapter import Plan, Snapshot, reconcile_inputs
from utils.iiko_stoplists_handoff import Batch
from utils.iiko_stoplists_source import reconcile
from utils.stoplists_outbox_fixture import (
    FixtureStore, OutboxError, ScriptedMockSender, MockOutcome, _identity, _names, _recipient, _utc,
)
from utils.stoplists_runtime_fixture import _decode, _encode, _mapping, _enabled, READ_FLAG, DISPATCH_FLAG
from utils.stoplists_preview import SummaryPoint, event_preview, summary_preview
from utils.stoplists_schedule_preview import _route, planned_summary_slot
from utils import stoplists_worker_fence_fixture as worker_fence

MULTI_FLAG = "WOKKER_STOPLIST_MULTI_ROUTE_FIXTURE"
MAX_ROUTES = 100
POLL_INTERVAL = timedelta(minutes=5)
POLL_LEASE = timedelta(minutes=10)


def _on(flag):
    return os.getenv(MULTI_FLAG) == "1" and _enabled(flag)


@dataclass(frozen=True)
class Route:
    route_id: str
    revision: int
    plan: dict
    recipient: object
    valid_until: datetime


def source_authority(source_plan):
    # Expiry renewal alone is allowed. Mapping, exact account-plan authority
    # revision and every terminal group must remain immutable.
    return _identity([source_plan.authority_revision, sorted(
        (s.organization_id, s.terminal_group_id,p) for s,p in _mapping(source_plan).items())])


def route_authority(route, points):
    _route(route.route_id)
    if type(route.revision) is not int or route.revision < 1:
        raise OutboxError("invalid_route_revision")
    validate_plan(route.plan,points)
    _recipient(route.recipient,route.plan)
    return _identity([route.route_id,route.revision,route.plan,_names(route.plan,points),_utc(route.valid_until).isoformat()])


def _checked_routes(routes,points,source_plan):
    if (type(routes) is not tuple or not 1<=len(routes)<=MAX_ROUTES
            or any(type(r) is not Route for r in routes)):
        raise OutboxError("route_scope_mismatch")
    authorities={}
    recipients=set()
    covered=set()
    mapping=_mapping(source_plan)
    expected=set(mapping.values())
    if not expected or expected!=set(key for _,key in source_plan.organizations):
        raise OutboxError("group_scope_mismatch")
    for route in routes:
        authority=route_authority(route,points)
        receiver=_recipient(route.recipient,route.plan)
        if route.route_id in authorities or receiver in recipients:
            # One Telegram destination/topic can hold both modes for a route;
            # never create two competing daily summaries for the same recipient.
            raise OutboxError("duplicate_route_or_recipient")
        if _utc(route.valid_until)>_utc(source_plan.valid_until):
            raise OutboxError("route_expiry_mismatch")
        authorities[route.route_id]=(authority,_utc(route.valid_until))
        recipients.add(receiver)
        covered.update(route.plan["restaurants"])
    if covered!=expected:
        raise OutboxError("route_scope_mismatch")
    return authorities,mapping


def _authority_rows(cur,source_plan,authorities,now,routes):
    worker_fence.verify_plans(cur,routes)
    cur.execute("SELECT authority FROM public.stoplists_multi_fixture_source WHERE singleton FOR SHARE")
    if cur.fetchone()!=(source_authority(source_plan),):
        raise OutboxError("source_authority_changed")
    cur.execute("""SELECT route_id::text,authority,enabled,valid_until
                    FROM public.stoplists_multi_fixture_routes ORDER BY route_id FOR SHARE""")
    rows=cur.fetchall()
    if {uid:(auth,_utc(expiry)) for uid,auth,_,expiry in rows}!=authorities:
        raise OutboxError("authority_changed")
    return {uid for uid,_,enabled,expiry in rows if enabled and now<=expiry}


def _lock_store(cur):
    fenced=worker_fence.fence(cur)
    cur.execute("SELECT pg_advisory_xact_lock(1904821)")
    cur.execute("SELECT to_regclass('public.stoplists_runtime_fixture_owner')")
    if cur.fetchone()[0] is not None:
        raise OutboxError("singleton_fixture_present")
    cur.execute("""SELECT EXISTS(SELECT 1 FROM public.stoplists_outbox_draft o
        LEFT JOIN public.stoplists_multi_fixture_bindings b ON b.outbox_id=o.id
        WHERE b.outbox_id IS NULL)""")
    if cur.fetchone()[0]:
        raise OutboxError("unscoped_outbox")
    return fenced


def _bind(cur,uid,route_id):
    cur.execute("INSERT INTO public.stoplists_multi_fixture_bindings VALUES(%s,%s)",(uid,route_id))


def _summary(route,names,mapping,accepted,labels,now):
    summary=[]
    for key in names:
        scopes=[scope for scope,point in mapping.items() if point==key]
        items=None
        if scopes and all(scope in accepted for scope in scopes):
            dedup={}
            for scope in scopes:
                for entry in accepted[scope].entries:
                    if entry.status!="STOP":
                        continue
                    label=labels[(scope,entry.key)]
                    if entry.key in dedup and dedup[entry.key]!=label:
                        raise OutboxError("catalog_conflict")
                    dedup[entry.key]=label
            items=tuple(dedup[k] for k in sorted(dedup,key=lambda k:(k.product_id,k.size_id or "")))
        summary.append(SummaryPoint(key,items))
    return summary_preview(names,tuple(summary),now)


@dataclass(frozen=True)
class PollClaim:
    token: str
    authority: str
    started_at: datetime


class MultiRouteScheduler:
    def __init__(self,store):
        if type(store) is not FixtureStore:
            raise OutboxError("fixture_only")
        self.store=store

    def claim_poll(self,routes,points,source_plan,now):
        """One durable source-cycle claim shared by every route and worker.
        No built-in transport or scheduler loop. A failed/interrupted read never
        causes an immediate provider retry, and an expired lease waits a fresh
        full interval before any replacement observation.
        """
        if not _on(READ_FLAG):
            return None
        now=_utc(now)
        if type(source_plan) is not Plan or not source_plan.valid(now):
            raise OutboxError("source_authority_changed")
        authorities,_=_checked_routes(routes,points,source_plan)
        with self.store.transaction() as cur:
            _lock_store(cur)
            if not _authority_rows(cur,source_plan,authorities,now,routes):
                return None
            cur.execute("INSERT INTO public.stoplists_multi_fixture_poll(singleton,next_due) VALUES(TRUE,%s) ON CONFLICT DO NOTHING",(now,))
            cur.execute("SELECT next_due,claim_token,lease_until FROM public.stoplists_multi_fixture_poll WHERE singleton FOR UPDATE")
            next_due,prior,lease=cur.fetchone()
            if prior is not None:
                if now>=lease:
                    cur.execute("""UPDATE public.stoplists_multi_fixture_poll SET next_due=%s,
                        claim_token=NULL,lease_until=NULL WHERE singleton""",(now+POLL_INTERVAL,))
                return None
            if now<next_due:
                return None
            token=str(uuid4())
            cur.execute("""UPDATE public.stoplists_multi_fixture_poll SET claim_token=%s,lease_until=%s,
                next_due=%s WHERE singleton""",(token,now+POLL_LEASE,now+POLL_INTERVAL))
            return PollClaim(token,source_authority(source_plan),now)

    def finish_poll(self,claim,source_plan,now):
        """CAS release after the bounded read has terminated; never retry the read.
        Publication itself is separately atomic and replay-safe.
        """
        now=_utc(now)
        if (type(claim) is not PollClaim or claim.authority!=source_authority(source_plan)
                or now<claim.started_at):
            raise OutboxError("claim_scope_mismatch")
        with self.store.transaction() as cur:
            _lock_store(cur)
            cur.execute("""UPDATE public.stoplists_multi_fixture_poll SET next_due=GREATEST(next_due,%s),
                claim_token=NULL,lease_until=NULL WHERE singleton AND claim_token=%s AND lease_until>%s""",
                (now+POLL_INTERVAL,claim.token,now))
            return cur.rowcount==1

    def publish(self, routes, points, source_plan, batch, proofs, labels, now, *,poll_claim=None):
        """One global writer for all authorized destinations. Source fetch is
        upstream (#828), exactly once; no network call per route or restaurant.
        """
        if not _on(READ_FLAG):
            raise OutboxError("multi_fixture_off")
        now=_utc(now)
        if (type(source_plan) is not Plan or not source_plan.valid(now) or type(batch) is not Batch
                or batch.status!="freshness_unverified" or type(batch.snapshot) is not Snapshot
                or batch.freshness_proven!=0):
            raise OutboxError("snapshot_unavailable")
        authorities,mapping=_checked_routes(routes,points,source_plan)
        result=[]
        with self.store.transaction() as cur:
            # Singleton and multi-route cannot publish into one outbox.
            fenced=_lock_store(cur)
            if fenced or poll_claim is not None:
                if (type(poll_claim) is not PollClaim or poll_claim.authority!=source_authority(source_plan)
                        or not poll_claim.started_at<=batch.snapshot.observed_at<=now):
                    raise OutboxError("claim_scope_mismatch")
                cur.execute("SELECT 1 FROM public.stoplists_multi_fixture_poll WHERE singleton AND claim_token=%s AND lease_until>%s FOR UPDATE",(poll_claim.token,now))
                if cur.fetchone() is None:
                    raise OutboxError("claim_expired")
            active=_authority_rows(cur,source_plan,authorities,now,routes)
            if not active:
                return ()
            data=reconcile_inputs(batch.snapshot,proofs,current_plan=source_plan,now=now)
            if data["requested"]!=mapping or batch.expected!=len(mapping):
                raise OutboxError("group_scope_mismatch")
            cur.execute("SELECT organization_id::text,group_id::text,state_json FROM public.stoplists_multi_fixture_state")
            previous={}
            for org,group,raw in cur.fetchall():
                state=_decode(raw)
                if ((org,group)!=(state.scope.organization_id,state.scope.terminal_group_id)
                        or state.scope in previous or mapping.get(state.scope)!=state.restaurant_key):
                    raise OutboxError("prior_scope_mismatch")
                previous[state.scope]=state
            observations=reconcile(previous=previous,labels=labels,**data)
            accepted={o.scope:o.state for o in observations if o.reason in ("first_baseline","accepted")}
            for route in routes:
                if route.route_id not in active:
                    continue
                names=_names(route.plan,points)
                chat,topic=_recipient(route.recipient,route.plan)
                for obs in observations:
                    if obs.scope not in accepted or obs.state.restaurant_key not in names or not route.plan["monitor"]:
                        continue
                    # Point-level notifications cannot declare a removal when a
                    # second terminal group may still be STOP or unknown.
                    if fenced and sum(p==obs.state.restaurant_key for p in mapping.values())!=1:
                        continue
                    for placing in (True,False):
                        transitions=tuple(t for t in obs.transitions
                            if (t.after=="STOP" and t.before!="STOP" if placing else t.before=="STOP" and t.after!="STOP"))
                        if not transitions:
                            continue
                        name=names[obs.state.restaurant_key]
                        event_preview(transitions,name)
                        keys={_identity(t.identity):t for t in transitions}
                        if len(keys)!=len(transitions):
                            raise OutboxError("duplicate_transition")
                        uid=self.store._reserve_events(cur,chat,topic,name,keys)
                        if uid:
                            _bind(cur,uid,route.route_id)
                            result.append(uid)
                slot=planned_summary_slot(route.route_id,route.plan,points,now)
                if slot is not None:
                    body=_summary(route,names,mapping,accepted,labels,now)
                    uid=self.store._reserve_summary(cur,chat,topic,_identity(slot.key),body,str(uuid4()))
                    if uid:
                        _bind(cur,uid,route.route_id)
                        result.append(uid)
            # Update global state only after every route reservation succeeds.
            for scope,state in accepted.items():
                cur.execute("""INSERT INTO public.stoplists_multi_fixture_state VALUES(%s,%s,%s)
                    ON CONFLICT(organization_id,group_id) DO UPDATE SET state_json=EXCLUDED.state_json""",
                    (scope.organization_id,scope.terminal_group_id,_encode(state)))
            if not _on(READ_FLAG):
                raise OutboxError("multi_fixture_off")
        return tuple(result)

    def dispatch_tick(self,routes,points,source_plan,route_id,sender,now):
        """Mock only. Same owner authority fenced at claim, checked immediately
        before the scripted send; expired claims remain uncertain, never replay.
        """
        if not _on(DISPATCH_FLAG):
            return "disabled"
        if type(sender) is not ScriptedMockSender:
            raise OutboxError("mock_only")
        now=_utc(now)
        if type(source_plan) is not Plan or not source_plan.valid(now):
            raise OutboxError("source_authority_changed")
        authorities,_=_checked_routes(routes,points,source_plan)
        route=next((r for r in routes if r.route_id==route_id),None)
        if route is None:
            raise OutboxError("authority_changed")
        chat,topic=_recipient(route.recipient,route.plan)
        with self.store.transaction() as cur:
            _lock_store(cur)
            if route_id not in _authority_rows(cur,source_plan,authorities,now,routes):
                return "disabled"
            self.store._quarantine(cur,chat,topic,now)
            claim=self.store._claim(cur,chat,topic,now,60)
            if claim is not None:
                cur.execute("SELECT route_id::text FROM public.stoplists_multi_fixture_bindings WHERE outbox_id=%s",(claim.id,))
                if cur.fetchone()!=(route_id,):
                    raise OutboxError("claim_scope_mismatch")
        if claim is None:
            return "empty"
        with self.store.transaction() as cur:
            active=route_id in _authority_rows(cur,source_plan,authorities,now,routes)
            if not active or not _on(DISPATCH_FLAG):
                outcome=MockOutcome("unknown")
            else:
                # The row-share locks protect exact grant and worker epoch
                # throughout the bounded mock send. No real transport exists.
                try:
                    outcome=sender.send(claim)
                except Exception:
                    outcome=MockOutcome("unknown")
        return self.store.complete(route.recipient,claim,outcome)
