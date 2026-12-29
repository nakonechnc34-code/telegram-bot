"""Isolated scheduler/publication rehearsal; never registered in app.py.

No real transport is provided. Production enablement requires reviewed shared
account ownership, source freshness and recipient/ACL evidence, and a distinct
production store. The existing fixture DSN and sender restrictions remain.
"""
from datetime import datetime
from decimal import Decimal
import json
import os
from uuid import uuid4

from utils.iiko_stoplists_adapter import advance, reconcile_inputs, start
from utils.iiko_stoplists_source import Entry, GroupState, ItemKey, Scope, reconcile
from utils.stoplists_outbox_fixture import (
    FLAG, FixtureStore, OutboxError, ScriptedMockSender, _identity, _names, _recipient, dispatch_one,
)
from utils.stoplists_preview import SummaryPoint, event_preview, summary_preview
from utils.stoplists_schedule_preview import planned_summary_slot

READ_FLAG = "WOKKER_STOPLIST_RUNTIME_FIXTURE_READ"
DISPATCH_FLAG = "WOKKER_STOPLIST_RUNTIME_FIXTURE_DISPATCH"


def _enabled(flag):
    return os.getenv(FLAG) == "1" and os.getenv(flag) == "1"


def _encode(state):
    return json.dumps([{
        "org": state.scope.organization_id,
        "group": state.scope.terminal_group_id,
        "point": state.restaurant_key,
        "stamp": state.observed_at.isoformat(),
        "generation": state.generation,
        "entries": [[e.key.product_id, e.key.size_id, str(e.balance),
                     e.date_add.isoformat() if e.date_add else None]
                    for e in state.entries],
    }])


def _decode(raw):
    value = json.loads(raw)[0]
    scope = Scope(value["org"], value["group"])
    return GroupState(scope, value["point"], datetime.fromisoformat(value["stamp"]),
                      value["generation"], tuple(
        Entry(ItemKey(p, s), Decimal(b), datetime.fromisoformat(d) if d else None)
        for p, s, b, d in value["entries"]))


def _mapping(source_plan):
    orgs = dict(source_plan.organizations)
    return {s: orgs[s.organization_id] for s in source_plan.expected_scopes}


def _authority(route_id, route, source_plan, points):
    # Expiry renewal of otherwise identical plan is allowed. Mapping, exact
    # authority revision, recipient or configuration change requires rebaseline
    # under a separately reviewed owner action, never an implicit reset.
    return _identity([route_id, route, source_plan.authority_revision,
                      sorted((s.organization_id, s.terminal_group_id, p)
                             for s, p in _mapping(source_plan).items()),
                      _names(route, points)])


class FixtureScheduler:
    def __init__(self, store):
        if type(store) is not FixtureStore:
            raise OutboxError("fixture_only")
        self.store = store

    def begin(self, source_plan, broker_proof, *, clock):
        return start(source_plan, broker_proof, enabled=_enabled(READ_FLAG), clock=clock)

    async def tick(self, state, *, resolve_proof, check_account, record_account_hold,
                   claim, finish, transport, clock):
        """One scheduler tick == at most one gated adapter request; no retry loop."""
        async def allowed():
            return await resolve_proof() if _enabled(READ_FLAG) else None

        async def guarded(method, body):
            if not _enabled(READ_FLAG):
                raise OSError("fixture_off")
            return await transport(method, body)

        return await advance(state, enabled=_enabled(READ_FLAG), resolve_proof=allowed,
                             check_account=check_account, record_account_hold=record_account_hold,
                             claim=claim, finish=finish, transport=guarded, clock=clock)

    def publish(self, grant, route_id, route, points, source_plan, snapshot, proofs, labels, now):
        """Publish only exact qualified fixture evidence, under one atomic writer.

        This deliberately accepts only a single immutable route in one disposable
        DB; a production multi-route fanout/authority verifier is not implicit.
        """
        if not _enabled(READ_FLAG):
            raise OutboxError("runtime_fixture_off")
        chat, topic = _recipient(grant, route)
        slot = planned_summary_slot(route_id, route, points, now)
        names = _names(route, points)
        mapping = _mapping(source_plan)
        if not mapping or set(mapping.values()) != set(names):
            raise OutboxError("route_scope_mismatch")
        data = reconcile_inputs(snapshot, proofs, current_plan=source_plan, now=now)
        if data["requested"] != mapping:
            raise OutboxError("group_scope_mismatch")
        authority = _authority(route_id, route, source_plan, points)
        result = []
        with self.store.transaction() as cur:
            # One writer across the fixture. The permanent one-route identity
            # prevents duplicate generations arising from a second route.
            cur.execute("SELECT pg_advisory_xact_lock(1904821)")
            cur.execute("SELECT to_regclass('public.stoplists_multi_fixture_source')")
            if cur.fetchone()[0] is not None:
                raise OutboxError("multi_fixture_present")
            cur.execute("SELECT route_id::text,authority FROM public.stoplists_runtime_fixture_owner")
            owner = cur.fetchone()
            if owner is None:
                cur.execute("INSERT INTO public.stoplists_runtime_fixture_owner VALUES(TRUE,%s,%s)",
                            (route_id, authority))
            elif owner != (route_id, authority):
                raise OutboxError("authority_changed")
            cur.execute("SELECT state_json FROM public.stoplists_runtime_fixture_state")
            previous = {}
            for (raw,) in cur.fetchall():
                state = _decode(raw)
                if state.scope in previous or mapping.get(state.scope) != state.restaurant_key:
                    raise OutboxError("prior_scope_mismatch")
                previous[state.scope] = state
            observations = reconcile(previous=previous, labels=labels, **data)
            for obs in observations:
                if obs.reason not in ("first_baseline", "accepted"):
                    continue
                state = obs.state
                if route["monitor"]:
                    for placing in (True, False):
                        transitions = tuple(t for t in obs.transitions
                                            if (t.after == "STOP" and t.before != "STOP" if placing
                                                else t.before == "STOP" and t.after != "STOP"))
                        if transitions:
                            event_preview(transitions, names[state.restaurant_key])
                            keys = {_identity(t.identity): t for t in transitions}
                            if len(keys) != len(transitions):
                                raise OutboxError("duplicate_transition")
                            uid = self.store._reserve_events(cur, chat, topic,
                                                            names[state.restaurant_key], keys)
                            if uid:
                                result.append(uid)
                cur.execute("""INSERT INTO public.stoplists_runtime_fixture_state
                    (organization_id,group_id,state_json) VALUES(%s,%s,%s)
                    ON CONFLICT(organization_id,group_id) DO UPDATE SET state_json=EXCLUDED.state_json""",
                            (state.scope.organization_id, state.scope.terminal_group_id, _encode(state)))
            if slot is not None:
                accepted = {o.scope: o.state for o in observations
                            if o.reason in ("first_baseline", "accepted")}
                summary = []
                for key in names:
                    scopes = [s for s,p in mapping.items() if p == key]
                    items = None
                    if all(s in accepted for s in scopes):
                        dedup = {}
                        for s in scopes:
                            for e in accepted[s].entries:
                                if e.status == "STOP":
                                    label = labels[(s, e.key)]
                                    if e.key in dedup and dedup[e.key] != label:
                                        raise OutboxError("catalog_conflict")
                                    dedup[e.key] = label
                        items = tuple(dedup[k] for k in sorted(dedup, key=lambda k: (k.product_id,k.size_id or "")))
                    summary.append(SummaryPoint(key,items))
                body = summary_preview(names, tuple(summary), now)
                uid = self.store._reserve_summary(cur, chat, topic, _identity(slot.key), body, str(uuid4()))
                if uid:
                    result.append(uid)
            if not _enabled(READ_FLAG):
                raise OutboxError("runtime_fixture_off")
        return tuple(result)

    def dispatch_tick(self, grant, sender, now):
        if not _enabled(DISPATCH_FLAG):
            return "disabled"
        if type(sender) is not ScriptedMockSender:
            raise OutboxError("mock_only")
        # Claim recovery never replays an expired claim. All sends remain concrete mock.
        self.store.quarantine_expired(grant, now)
        return dispatch_one(self.store, grant, sender, now)
