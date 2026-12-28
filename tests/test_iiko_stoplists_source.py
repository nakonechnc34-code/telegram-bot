"""Public, invented identifiers only. No HTTP, DB, or Telegram."""
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from utils.iiko_stoplists_source import (
    ItemKey, ProductLabel, Scope, SourceError, parse_signals, reconcile,
)


def uid(n):
    return str(UUID(int=n))


O, G, H, J = map(uid, (1, 2, 3, 4))
P, M, SZ, SZ2 = map(uid, (10, 11, 12, 13))
A, B = Scope(O, G), Scope(O, H)
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
ADD = "2026-01-01 00:00:00.000"
DISH = ItemKey(P, SZ)
ADDON = ItemKey(M)
LABELS = {(A, DISH): ProductLabel("Вок", "Стандарт"),
          (A, ADDON): ProductLabel("Курица", kind="modifier"),
          (B, DISH): ProductLabel("Вок", "Стандарт")}
ROUTES = {A: "mock-a", B: "mock-b"}


def row(product=P, size=SZ, balance=0):
    return {"productId": product, "sizeId": size,
            "balance": balance, "sku": "mock", "dateAdd": ADD}


def response(*groups):
    return {"correlationId": uid(99), "terminalGroupStopLists": [
        {"organizationId": O, "items": [
            {"terminalGroupId": scope.terminal_group_id, "items": rows}
            for scope, rows in groups
        ]}
    ]}


def signal(scope=A, full=True, stamp=ADD):
    return {"eventType": "StopListUpdate", "eventTime": stamp,
            "organizationId": scope.organization_id, "correlationId": uid(98),
            "eventInfo": {"terminalGroupsStopListsUpdates": [
                {"id": scope.terminal_group_id, "isFull": full}
            ]}}


class StopListsSourceTest(unittest.TestCase):
    def apply(self, payload, old=None, sec=0, proven=None, labels=None, **kw):
        return reconcile(payload, requested=ROUTES, previous=old or {},
                         proven_live_complete=ROUTES if proven is None else proven,
                         labels=LABELS if labels is None else labels,
                         observed_at=T0 + timedelta(seconds=sec),
                         return_size=kw.get("return_size", True))

    def initial(self):
        observations = self.apply(response((A, []), (B, [])))
        return {x.scope: x.state for x in observations}

    def test_silent_initial_baseline(self):
        obs = self.apply(response((A, [row()]), (B, [])))
        self.assertEqual(["first_baseline", "first_baseline"], [x.reason for x in obs])
        self.assertFalse(any(x.transitions for x in obs))
        self.assertEqual(obs[0].state.entries[0].status, "STOP")

    def test_dish_and_modifier_stopped(self):
        observations = self.apply(response((A, [row(), row(M, None)]), (B, [])),
                                  self.initial(), sec=1)
        changes = observations[0].transitions
        self.assertEqual({("AVAILABLE", "STOP")}, {(c.before, c.after) for c in changes})
        self.assertEqual(["item", "modifier"], [c.label.kind for c in changes])
        self.assertTrue(all(c.restaurant_key == "mock-a" and c.balance == 0 for c in changes))
        self.assertEqual(T0, changes[0].date_add)
        self.assertEqual(0, len(observations[1].transitions))

    def test_negative_is_stop(self):
        obs = self.apply(response((A, [row(balance=-1)]), (B, [])), self.initial(), sec=1)
        self.assertEqual("STOP", obs[0].transitions[0].after)

    def test_positive_limited_and_quantity_changes_do_not_spam(self):
        old = self.initial()
        obs = self.apply(response((A, [row(balance=Decimal("3.5"))]), (B, [])), old, sec=1)
        self.assertEqual("LIMITED", obs[0].transitions[0].after)
        self.assertEqual(Decimal("3.5"), obs[0].transitions[0].balance)
        prior = {x.scope: x.state for x in obs}
        obs = self.apply(response((A, [row(balance=1)]), (B, [])), prior, sec=2)
        self.assertFalse(obs[0].transitions)
        prior = {x.scope: x.state for x in obs}
        obs = self.apply(response((A, [row(balance=0)]), (B, [])), prior, sec=3)
        self.assertEqual(("LIMITED", "STOP"), (obs[0].transitions[0].before, obs[0].transitions[0].after))

    def test_explicit_empty_group_removes_stop(self):
        old = self.initial()
        prior = {x.scope: x.state for x in self.apply(response((A, [row()]), (B, [])), old, sec=1)}
        changes = self.apply(response((A, []), (B, [])), prior, sec=2)[0].transitions
        self.assertEqual(("STOP", "AVAILABLE"), (changes[0].before, changes[0].after))
        self.assertIsNone(changes[0].balance)

    def test_duplicate_and_repeated_snapshot(self):
        prior = self.initial()
        obs = self.apply(response((A, [row()]), (B, [])), prior, sec=1)
        again = self.apply(response((A, [row()]), (B, [])), prior, sec=1)
        self.assertEqual(obs[0].transitions[0].identity, again[0].transitions[0].identity)
        new = {x.scope: x.state for x in obs}
        self.assertFalse(self.apply(response((A, [row()]), (B, [])), new, sec=2)[0].transitions)
        self.assertEqual("stale", self.apply(response((A, []), (B, [])), new, sec=1)[0].reason)

    def test_stop_remove_stop_has_new_event_generation(self):
        prior = self.initial()
        ids = []
        for i, contents in enumerate(([row()], [], [row()]), 1):
            obs = self.apply(response((A, contents), (B, [])), prior, sec=i)
            ids.append(obs[0].transitions[0].identity)
            prior = {x.scope: x.state for x in obs}
        self.assertEqual(3, len(set(ids)))

    def test_missing_group_not_empty_group(self):
        prior = {x.scope: x.state for x in self.apply(response((A, [row()]), (B, [])))}
        obs = self.apply(response((B, [row()])), prior, sec=1)
        self.assertEqual("absent_group", obs[0].reason)
        self.assertIs(prior[A], obs[0].state)
        self.assertFalse(obs[0].transitions)
        self.assertEqual("STOP", obs[1].transitions[0].after)

    def test_offline_group_does_not_remove_and_other_group_progresses(self):
        prior = {x.scope: x.state for x in self.apply(response((A, [row()]), (B, [])))}
        obs = self.apply(response((A, []), (B, [row()])), prior, sec=1, proven={B})
        self.assertEqual("unqualified", obs[0].reason)
        self.assertIs(prior[A], obs[0].state)
        self.assertEqual("STOP", obs[1].transitions[0].after)

    def test_invalid_balance_not_zero(self):
        prior = self.initial()
        for value in (None, True, "0", float("nan"), float("inf"), 10**20):
            with self.subTest(value=value):
                obs = self.apply(response((A, [row(balance=value)]), (B, [row()])), prior, sec=1)
                self.assertEqual("invalid_group", obs[0].reason)
                self.assertEqual("STOP", obs[1].transitions[0].after)

    def test_duplicate_item_and_unknown_mapping(self):
        prior = self.initial()
        obs = self.apply(response((A, [row(), row()]), (B, [])), prior, sec=1)
        self.assertEqual("invalid_group", obs[0].reason)
        obs = self.apply(response((A, [row(uid(333))]), (B, [])), prior, sec=1)
        self.assertEqual("unknown_item", obs[0].reason)

    def test_bad_group_shape_isolated(self):
        prior = self.initial()
        payload = response((A, []), (B, [row()]))
        del payload["terminalGroupStopLists"][0]["items"][0]["items"]
        obs = self.apply(payload, prior, sec=1)
        self.assertEqual("invalid_group", obs[0].reason)
        self.assertEqual("STOP", obs[1].transitions[0].after)

    def test_no_mapping_leak_or_duplicate_group(self):
        for bad in (response((A, []), (A, [])), response((Scope(O, J), []))):
            with self.assertRaises(SourceError):
                self.apply(bad)
        bad = response((A, []))
        bad["terminalGroupStopLists"][0]["organizationId"] = uid(1111)
        with self.assertRaises(SourceError):
            self.apply(bad)

    def test_require_return_size_true(self):
        with self.assertRaises(SourceError):
            self.apply(response((A, [])), return_size=False)

    def test_unsized_to_sized_conversion_not_false_removal(self):
        labels = dict(LABELS, **{})
        labels[A, ItemKey(P)] = ProductLabel("Вок")
        prior = {x.scope: x.state for x in self.apply(response((A, [row(P, None)]), (B, [])), labels=labels)}
        obs = self.apply(response((A, [row()]), (B, [])), prior, sec=1, labels=labels)
        self.assertEqual("ambiguous_size", obs[0].reason)
        self.assertFalse(obs[0].transitions)

    def test_sizes_are_independent_when_unambiguous(self):
        labels = LABELS | {(A, ItemKey(P, SZ2)): ProductLabel("Вок", "Большой")}
        prior = {x.scope: x.state for x in self.apply(response((A, [row(P,SZ), row(P,SZ2)]), (B, [])), labels=labels)}
        obs = self.apply(response((A, [row(P,SZ2)]), (B, [])), prior, sec=1, labels=labels)
        self.assertEqual([(DISH, "AVAILABLE")], [(x.key, x.after) for x in obs[0].transitions])

    def test_signal_is_only_wakeup_and_coalesces_duplicates(self):
        signals = parse_signals([signal(), signal(full=False, stamp="2026-01-01 00:01:00.000"),
                                 {"eventType": "DeliveryOrderUpdate"}], ROUTES)
        self.assertEqual(1, len(signals))
        self.assertEqual(A, signals[0].scope)
        self.assertFalse(signals[0].is_full_update)
        self.assertEqual(T0+timedelta(minutes=1), signals[0].event_time)

    def test_signal_rejects_bad_event_time_scope_and_boolean(self):
        for bad in (signal(full=1), signal(stamp="2026-01-01"), signal(Scope(O, J))):
            with self.subTest(bad=bad), self.assertRaises(SourceError):
                parse_signals([bad], ROUTES)

    def test_conflicting_mapping_must_rebaseline(self):
        old = self.initial()
        with self.assertRaises(SourceError):
            reconcile(response((A, [])), requested={A: "different"}, proven_live_complete={A},
                      previous=old, labels=LABELS, observed_at=T0+timedelta(seconds=1), return_size=True)

    def test_batch_eighteen_scopes_failures_are_local(self):
        points = {Scope(uid(1000+i), uid(2000+i)): f"mock-{i}" for i in range(18)}
        catalogue = {(scope, DISH): ProductLabel("Вок", "Стандарт") for scope in points}
        def batch(changed):
            return {"correlationId": uid(97), "terminalGroupStopLists": [
                {"organizationId": scope.organization_id, "items": [
                    {"terminalGroupId": scope.terminal_group_id, "items": rows}
                ]} for scope, rows in changed.items()
            ]}
        first = reconcile(batch({scope: [row()] for scope in points}), requested=points,
                          proven_live_complete=set(points), previous={}, labels=catalogue,
                          observed_at=T0, return_size=True)
        self.assertEqual(18, len(first))
        self.assertFalse(any(x.transitions for x in first))
        old = {x.scope: x.state for x in first}
        a, b, *healthy = points
        later = reconcile(batch({b: [row(balance="bad")], **{x: [] for x in healthy}}),
                          requested=points, proven_live_complete=set(points),
                          previous=old, labels=catalogue,
                          observed_at=T0+timedelta(seconds=1), return_size=True)
        self.assertEqual(["absent_group", "invalid_group"], [x.reason for x in later[:2]])
        self.assertTrue(all(x.state is old[x.scope] for x in later[:2]))
        self.assertEqual(16, sum(len(x.transitions) for x in later))
        self.assertEqual(set(healthy), {c.scope for x in later for c in x.transitions})
        self.assertTrue(all(c.after == "AVAILABLE" and c.restaurant_key == points[c.scope]
                            for x in later for c in x.transitions))

    def test_wrong_size_label_does_not_confirm_current_state(self):
        prior = self.initial()
        labels = LABELS | {(A, DISH): ProductLabel("Вок", None)}
        obs = self.apply(response((A, [row()]), (B, [])), prior, sec=1, labels=labels)
        self.assertEqual("unknown_item", obs[0].reason)
        self.assertFalse(obs[0].transitions)

    def test_bad_dateadd_does_not_remove_existing_stop(self):
        prior = {x.scope: x.state for x in self.apply(response((A, [row()]), (B, [])))}
        item = row(balance=1)
        item["dateAdd"] = "2026-01-01"
        obs = self.apply(response((A, [item]), (B, [])), prior, sec=1)
        self.assertEqual("invalid_group", obs[0].reason)
        self.assertIs(prior[A], obs[0].state)


if __name__ == "__main__":
    unittest.main()
