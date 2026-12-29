"""Mock broker on synthetic organizations only; no HTTP, credentials, DB or sends."""
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

from utils.iiko_stoplists_adapter import (
    BrokerProof, FreshnessProof, Method, Plan, Reply, advance, reconcile_inputs, start,
)
from utils.iiko_stoplists_source import ItemKey, ProductLabel, Scope, SourceError, reconcile


def key(n):
    return str(UUID(int=n))


T = datetime(2026, 1, 1, tzinfo=timezone.utc)
ORGS = tuple((key(100+i), f"mock-{i}") for i in range(18))
SCOPES = tuple(Scope(org, key(1000+i)) for i, (org, _) in enumerate(ORGS))
PRODUCT = key(8000)
ITEM = ItemKey(PRODUCT)
LABELS = {(scope, ITEM): ProductLabel("Доп", kind="modifier") for scope in SCOPES}
PLAN = Plan(ORGS, SCOPES, "synthetic-authority-revision", T+timedelta(minutes=30))
PROOF = BrokerProof(*map(UUID, map(key, (199, 200, 201, 202))), PLAN, True, True)
CORR = key(9999)


def wrapped(scopes, group_rows):
    orgs = {}
    for scope in scopes:
        orgs.setdefault(scope.organization_id, []).append(group_rows(scope))
    return [{"organizationId": org, "items": items} for org, items in orgs.items()]


def org_response(scopes=SCOPES):
    return {"correlationId": CORR, "organizations": [{"id": s.organization_id} for s in scopes]}


def group_response(active=SCOPES, sleeping=()):
    def row(scope):
        return {"id": scope.terminal_group_id, "organizationId": scope.organization_id,
                "name": "sample terminal", "address": None, "timeZone": "03:00:00"}
    return {"correlationId": CORR, "terminalGroups": wrapped(active, row),
            "terminalGroupsInSleep": wrapped(sleeping, row)}


def alive_response(alive=SCOPES, offline=()):
    return {"correlationId": CORR, "isAliveStatus": [
        {"organizationId": scope.organization_id, "terminalGroupId": scope.terminal_group_id,
         "isAlive": state} for state, scopes in ((True, alive), (False, offline)) for scope in scopes
    ]}


def stops_response(scopes=SCOPES, rows=None):
    rows = rows if rows is not None else {
        scope: [{"productId": PRODUCT, "sizeId": None, "balance": 0, "dateAdd": None,
                 "unrelatedValue": "must not propagate"}] for scope in scopes
    }
    return {"correlationId": CORR, "terminalGroupStopLists": wrapped(
        scopes, lambda scope: {"terminalGroupId": scope.terminal_group_id, "items": rows[scope]})}


class MockBroker:
    def __init__(self):
        self.now = T
        self.proof = PROOF
        self.account_open = True
        self.allow_claim = True
        self.allow_finish = True
        self.allow_record = True
        self.calls = []
        self.claims = []
        self.finishes = []
        self.holds = []
        self.used_scopes = {}
        self.account_checks = []
        self.withdraw_after_transport = False
        self.responses = {Method.ORGANIZATIONS: org_response(), Method.GROUPS: group_response(),
                          Method.ALIVE: alive_response(), Method.STOP_LISTS: stops_response()}

    def clock(self):
        return self.now

    async def resolve(self):
        return self.proof

    async def check_account(self, scope):
        self.account_checks.append(scope)
        return self.account_open

    async def hold(self, scope, retry):
        self.holds.append((scope, retry))
        if self.allow_record:
            self.account_open = False
        return self.allow_record

    async def claim(self, scope, owner):
        self.claims.append((scope, owner))
        if not self.allow_claim or self.used_scopes.get(scope, T) > self.now:
            return False
        self.used_scopes[scope] = self.now+timedelta(seconds=30)
        return True

    async def finish(self, scope, hold, seconds, owner):
        self.finishes.append((scope, hold, seconds, owner))
        return self.allow_finish

    async def transport(self, method, data):
        self.calls.append((method, data))
        response = self.responses[method]
        if self.withdraw_after_transport:
            self.proof = None
        return response if type(response) is Reply else Reply(200, response, 1000)

    async def step(self, state, *, enabled=True):
        return await advance(state, enabled=enabled, resolve_proof=self.resolve,
                             check_account=self.check_account, record_account_hold=self.hold,
                             claim=self.claim, finish=self.finish, transport=self.transport,
                             clock=self.clock)

    def start(self):
        return start(PLAN, PROOF, enabled=True, clock=self.clock).state

    async def complete(self):
        state = self.start()
        for _ in range(4):
            answer = await self.step(state)
            state = answer.state
            self.now += timedelta(seconds=30)
        return answer


def proof(snapshot, scope, **kwargs):
    defaults = {"scope": scope, "correlation_id": snapshot.correlation_id,
                "observed_at": snapshot.observed_at, "confirmed_at": snapshot.observed_at,
                "valid_until": snapshot.observed_at+timedelta(seconds=90),
                "source_verified": True, "complete": True}
    return FreshnessProof(**(defaults | kwargs))


class StopListsAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_defaults_are_off(self):
        broker = MockBroker()
        self.assertEqual("disabled", start(PLAN, PROOF, clock=broker.clock).status)
        state = broker.start()
        self.assertEqual("disabled", (await broker.step(state, enabled=False)).status)
        self.assertFalse(broker.calls or broker.claims or broker.account_checks)

    async def test_unqualified_credentials_or_account_proof_remains_off(self):
        broker = MockBroker()
        for candidate in (replace(PROOF, shared_coordination_verified=False),
                          replace(PROOF, credential_owner_verified=False),
                          replace(PROOF, stoplists=PROOF.dictionaries)):
            self.assertEqual("unqualified", start(PLAN, candidate, enabled=True, clock=broker.clock).status)
        self.assertFalse(broker.calls)

    async def test_ambiguous_authority_never_expands_organizations(self):
        broker = MockBroker()
        invalid = replace(PLAN, organizations=PLAN.organizations+(ORGS[0],))
        self.assertEqual("unqualified", start(invalid, replace(PROOF, authorized_plan=invalid),
                                             enabled=True, clock=broker.clock).status)

    async def test_complete_network_four_bounded_batches(self):
        broker = MockBroker()
        answer = await broker.complete()
        self.assertEqual("snapshot_ready", answer.status)
        self.assertEqual(list(Method), [m for m, _ in broker.calls])
        first, groups, alive, stops = [payload for _, payload in broker.calls]
        self.assertEqual({"organizationIds": [org for org, _ in ORGS],
                          "returnAdditionalInfo": False, "includeDisabled": False}, first)
        self.assertEqual(18, len(groups["organizationIds"]))
        self.assertEqual(18, len(alive["terminalGroupIds"]))
        self.assertTrue(stops["returnSize"])
        self.assertEqual(set(s.terminal_group_id for s in SCOPES), set(stops["terminalGroupsIds"]))
        self.assertEqual([PROOF.dictionaries, PROOF.dictionaries, PROOF.pos_availability, PROOF.stoplists],
                         [scope for scope, _ in broker.claims])
        self.assertEqual(4, len(broker.finishes))
        self.assertEqual({PROOF.account}, set(broker.account_checks))
        snapshot = answer.state.snapshot
        self.assertEqual(18, len(snapshot.requested))
        self.assertEqual((), snapshot.organization_exceptions)
        inputs = reconcile_inputs(snapshot, current_plan=PLAN, now=broker.now)
        self.assertEqual(frozenset(), inputs["proven_live_complete"])
        self.assertNotIn("unrelatedValue", str(inputs["payload"]))
        self.assertTrue(all(x.reason == "unqualified" for x in reconcile(
            **inputs, previous={}, labels=LABELS)))
        verified = reconcile_inputs(snapshot, [proof(snapshot, scope) for scope in SCOPES],
                                    current_plan=PLAN, now=broker.now)
        results = reconcile(**verified, previous={}, labels=LABELS)
        self.assertTrue(all(x.reason == "first_baseline" and not x.transitions for x in results))

    async def test_dictionary_budget_shared_wait_no_second_transport(self):
        broker = MockBroker()
        first = await broker.step(broker.start())
        second = await broker.step(first.state)
        self.assertEqual("waiting", second.status)
        self.assertEqual(first.state, second.state)
        self.assertEqual([Method.ORGANIZATIONS], [x[0] for x in broker.calls])
        broker.now += timedelta(seconds=30)
        self.assertEqual("ready", (await broker.step(second.state)).status)
        self.assertEqual([Method.ORGANIZATIONS, Method.GROUPS], [x[0] for x in broker.calls])

    async def test_429_records_account_and_limit_no_retry(self):
        broker = MockBroker()
        broker.responses[Method.ORGANIZATIONS] = Reply(429, None, 1, 123)
        answer = await broker.step(broker.start())
        self.assertEqual("rate_limited", answer.status)
        self.assertTrue(answer.state.halted)
        self.assertEqual([(PROOF.account, 123)], broker.holds)
        self.assertEqual((PROOF.dictionaries, False, 123), broker.finishes[0][:3])
        self.assertEqual("halted", (await broker.step(answer.state)).status)
        self.assertEqual(1, len(broker.calls))

    async def test_429_long_hold_and_coordination_failure(self):
        broker = MockBroker()
        broker.allow_record = False
        broker.responses[Method.ORGANIZATIONS] = Reply(429, None, 1, 100000)
        answer = await broker.step(broker.start())
        self.assertEqual("account_hold_unconfirmed", answer.status)
        self.assertTrue(answer.state.halted)
        self.assertEqual((PROOF.dictionaries, True, 0), broker.finishes[0][:3])

    async def test_account_pause_and_no_claim(self):
        broker = MockBroker()
        broker.account_open = False
        self.assertEqual("unqualified", (await broker.step(broker.start())).status)
        self.assertFalse(broker.calls or broker.claims)
        broker.account_open = True
        broker.allow_claim = False
        self.assertEqual("waiting", (await broker.step(broker.start())).status)
        self.assertFalse(broker.calls)

    async def test_unconfirmed_finish_blocks_success(self):
        broker = MockBroker()
        broker.allow_finish = False
        answer = await broker.step(broker.start())
        self.assertEqual("unavailable", answer.status)
        self.assertTrue(answer.state.halted)
        self.assertIsNone(answer.state.snapshot)

    async def test_revocation_before_transport(self):
        broker = MockBroker()
        broker.proof = replace(PROOF, credential_owner_verified=False)
        answer = await broker.step(broker.start())
        self.assertEqual("unqualified", answer.status)
        self.assertFalse(broker.calls)

    async def test_revocation_after_transport(self):
        broker = MockBroker()
        broker.withdraw_after_transport = True
        answer = await broker.step(broker.start())
        self.assertEqual("unqualified", answer.status)
        self.assertTrue(answer.state.halted)
        self.assertEqual((), answer.state.discovered_orgs)

    async def test_status_denied_oversized_and_error_no_retry(self):
        for response, code in ((Reply(401, None, 1), "permission_denied"),
                               (Reply(403, None, 1), "permission_denied"),
                               (Reply(500, None, 1), "unavailable"),
                               (Reply(200, org_response(), 10**8), "unavailable")):
            with self.subTest(response=response):
                broker = MockBroker()
                broker.responses[Method.ORGANIZATIONS] = response
                answer = await broker.step(broker.start())
                self.assertEqual(code, answer.status)
                self.assertTrue(answer.state.halted)
                self.assertEqual(1, len(broker.calls))

    async def test_tampered_state_cannot_expand_request(self):
        broker = MockBroker()
        state = replace(broker.start(), method=Method.GROUPS, discovered_orgs=(key(9021),))
        self.assertEqual("unqualified", (await broker.step(state)).status)
        self.assertFalse(broker.calls)

    async def test_malformed_and_unexpected_provider_scope(self):
        for bad in ({"correlationId": CORR}, org_response((Scope(key(9990),key(9991)),)),
                    org_response((SCOPES[0], SCOPES[0]))):
            broker = MockBroker()
            broker.responses[Method.ORGANIZATIONS] = bad
            answer = await broker.step(broker.start())
            self.assertEqual("unavailable", answer.status)
            self.assertTrue(answer.state.halted)
            self.assertEqual(1, len(broker.calls))

    async def test_missing_sleep_offline_or_bad_group_does_not_remove_stop(self):
        broker = MockBroker()
        good = SCOPES[4:]
        broker.responses[Method.ORGANIZATIONS] = org_response(SCOPES[1:])
        broker.responses[Method.GROUPS] = group_response(SCOPES[2:], sleeping=(SCOPES[1],))
        broker.responses[Method.ALIVE] = alive_response(SCOPES[3:], offline=(SCOPES[2],))
        broker.responses[Method.STOP_LISTS] = stops_response(SCOPES[3:],
            {SCOPES[3]: [{"productId":PRODUCT, "balance":"not a number"}],
             **{scope: [] for scope in good}})
        answer = await broker.complete()
        snapshot = answer.state.snapshot
        self.assertEqual("snapshot_ready", answer.status)
        stops = broker.calls[-1][1]
        self.assertEqual(set(s.terminal_group_id for s in SCOPES[3:]), set(stops["terminalGroupsIds"]))
        self.assertEqual((SCOPES[0].organization_id, SCOPES[1].organization_id),
                         snapshot.organization_exceptions)
        self.assertEqual(set(good), set(snapshot.terminal_candidates))
        inputs = reconcile_inputs(snapshot, [proof(snapshot,s) for s in good],
                                  current_plan=PLAN, now=broker.now)
        baseline = {x.scope:x.state for x in reconcile(stops_response(),
                    requested=dict(zip(SCOPES, (point for _,point in ORGS))),
                    proven_live_complete=set(SCOPES), previous={}, labels=LABELS,
                    observed_at=T, return_size=True)}
        observations = reconcile(**inputs, previous=baseline, labels=LABELS)
        affected = {o.scope:o for o in observations}
        self.assertTrue(all(affected[s].state is baseline[s] and not affected[s].transitions for s in SCOPES[:4]))
        self.assertEqual(14, sum(len(o.transitions) for o in observations))
        self.assertEqual({"AVAILABLE"}, {c.after for o in observations for c in o.transitions})

    async def test_no_live_groups_never_requests_empty_lists(self):
        broker = MockBroker()
        broker.responses[Method.ALIVE] = alive_response((), offline=SCOPES)
        first = await broker.step(broker.start())
        broker.now += timedelta(seconds=30)
        second = await broker.step(first.state)
        broker.now += timedelta(seconds=30)
        third = await broker.step(second.state)
        self.assertEqual("no_confirmed_groups", third.status)
        self.assertIsNone(third.state.snapshot)
        self.assertEqual(3, len(broker.calls))

    async def test_proof_bound_to_scope_response_time_and_current_plan(self):
        broker = MockBroker()
        snapshot = (await broker.complete()).state.snapshot
        unknown = Scope(key(8888),key(8889))
        for bad in (proof(snapshot, unknown), proof(snapshot, SCOPES[0], correlation_id=key(3333)),
                    proof(snapshot, SCOPES[0], observed_at=T)):
            with self.assertRaises(SourceError):
                reconcile_inputs(snapshot, [bad], current_plan=PLAN, now=broker.now)
        with self.assertRaises(SourceError):
            reconcile_inputs(snapshot, current_plan=replace(PLAN, authority_revision="revoked"), now=broker.now)
        with self.assertRaises(SourceError):
            reconcile_inputs(snapshot, current_plan=PLAN, now=broker.now+timedelta(minutes=3))

    async def test_proof_incomplete_expired_or_future_not_enough(self):
        broker = MockBroker()
        snapshot = (await broker.complete()).state.snapshot
        proofs = [proof(snapshot, SCOPES[0], complete=False),
                  proof(snapshot, SCOPES[1], source_verified=False),
                  proof(snapshot, SCOPES[2], valid_until=snapshot.observed_at),
                  proof(snapshot, SCOPES[3], confirmed_at=broker.now+timedelta(seconds=1)),
                  proof(snapshot, SCOPES[4])]
        inputs = reconcile_inputs(snapshot, proofs, current_plan=PLAN, now=broker.now)
        self.assertEqual({SCOPES[4]}, set(inputs["proven_live_complete"]))

    async def test_new_resume_after_max_age_is_denied(self):
        broker = MockBroker()
        state = broker.start()
        broker.now += timedelta(minutes=11)
        answer = await broker.step(state)
        self.assertEqual("unqualified", answer.status)
        self.assertFalse(broker.calls)

    async def test_missing_retry_after_uses_shared_minimum_pause(self):
        for retry in (None, float("nan"), -2):
            broker = MockBroker()
            broker.responses[Method.ORGANIZATIONS] = Reply(429, None, 1, retry)
            answer = await broker.step(broker.start())
            self.assertEqual("rate_limited", answer.status)
            self.assertEqual([(PROOF.account, None)], broker.holds)
            self.assertEqual((PROOF.dictionaries, False, 60), broker.finishes[0][:3])

    async def test_non_boolean_claim_does_not_authorize_transport(self):
        broker = MockBroker()
        async def unconfirmed_claim(*_):
            return 1
        broker.claim = unconfirmed_claim
        answer = await broker.step(broker.start())
        self.assertEqual("waiting", answer.status)
        self.assertFalse(broker.calls)

    async def test_organization_group_identity_collision_cannot_fetch(self):
        broker = MockBroker()
        shared_group = Scope(SCOPES[1].organization_id, SCOPES[0].terminal_group_id)
        broker.responses[Method.GROUPS] = group_response((SCOPES[0], shared_group))
        first = await broker.step(broker.start())
        broker.now += timedelta(seconds=30)
        second = await broker.step(first.state)
        self.assertEqual("unavailable", second.status)
        self.assertTrue(second.state.halted)
        self.assertEqual(2, len(broker.calls))

    async def test_empty_provider_scope_does_not_request_everything(self):
        broker = MockBroker()
        broker.responses[Method.ORGANIZATIONS] = org_response(())
        answer = await broker.step(broker.start())
        self.assertEqual("no_confirmed_groups", answer.status)
        self.assertIsNone(answer.state.snapshot)
        self.assertEqual(1, len(broker.calls))

    async def test_unexpected_broker_error_has_fixed_hold_and_does_not_retry(self):
        broker = MockBroker()
        async def bad_transport(*_):
            raise RuntimeError("sensitive provider error must stay internal")
        broker.transport = bad_transport
        result = await broker.step(broker.start())
        self.assertEqual("unavailable", result.status)
        self.assertTrue(result.state.halted)
        self.assertIsNone(result.state.snapshot)
        self.assertEqual("halted", (await broker.step(result.state)).status)

    async def test_unexpected_account_hold_error_still_attempts_method_hold(self):
        broker = MockBroker()
        broker.responses[Method.ORGANIZATIONS] = Reply(429, None, 1, 180)
        async def bad_hold(*_):
            raise RuntimeError("database temporarily unavailable")
        broker.hold = bad_hold
        result = await broker.step(broker.start())
        self.assertEqual("account_hold_unconfirmed", result.status)
        self.assertTrue(result.state.halted)
        self.assertEqual((PROOF.dictionaries, False, 180), broker.finishes[0][:3])


if __name__ == "__main__":
    unittest.main()
