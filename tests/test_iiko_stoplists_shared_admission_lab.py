"""Test-only admission model. Invented traffic; no sockets, secrets, SQL or runtime use."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from math import isfinite
from threading import Lock
from uuid import UUID
import unittest

from utils.iiko_roster_sync_budget import backoff


SALES = "sales"
STOP = "stoplists"
# Existing Sales mock methods only. This table does NOT change its real allowlist
# or assert provider quota-group classification for Sales reporting methods.
SALES_METHODS = {
    "/api/v2/access_token": "auth",
    "/api/1/organizations": "dictionaries",
    "/api/inventory/v2/organizations/tree": "sales_catalogue",
    "/api/reporting/v1/olap/columns/get": "sales_reports",
    "/api/reporting/v1/olap/get": "sales_reports",
    "/api/reporting/v1/olap/presets/list": "sales_reports",
    "/api/nomenclature/v2/product/list": "sales_catalogue",
}
STOP_METHODS = {
    "/api/1/organizations": "dictionaries",
    "/api/1/terminal_groups": "dictionaries",
    "/api/1/terminal_groups/is_alive": "pos_availability",
    "/api/1/stop_lists": "stoplists",
}
METHODS = {SALES: SALES_METHODS, STOP: STOP_METHODS}


@dataclass(frozen=True)
class Request:
    account: UUID
    actor: str
    method: str
    operation_id: UUID


@dataclass(frozen=True)
class Pending:
    request: Request
    submitted: int
    expires: int
    bucket: str


@dataclass(frozen=True)
class Lease:
    request: Request
    owner: int  # lab-only generation; production needs durable unique fencing identity
    expires: int


class LabGate:
    """Reference semantics, deliberately not imported by runtime code.

    Time is deterministic synthetic monotonic integer seconds. Lock models the
    account-row serialized transaction, not real inter-process DB isolation.
    No provider operation is automatically performed or retried.
    """

    def __init__(self, account, *, qualified=False, account_gap=5,
                 bucket_gap=30, lease_seconds=12, lane_limit=32, queue_ttl=300,
                 seen_limit=4096):
        assert type(account) is UUID and bool(account.int)
        assert all(type(x) is int and x > 0 for x in
                   (account_gap, bucket_gap, lease_seconds, lane_limit, queue_ttl, seen_limit))
        self.account = account
        self.qualified = qualified is True
        self.account_gap, self.bucket_gap = account_gap, bucket_gap
        self.lease_seconds, self.lane_limit, self.queue_ttl = lease_seconds, lane_limit, queue_ttl
        self.seen_limit = seen_limit
        self.lock = Lock()
        self.pending = {SALES: deque(), STOP: deque()}
        self.seen = {}
        self.seen_count = {SALES: 0, STOP: 0}
        self.rate_feedback = set()
        self.expired = set()
        self.active = None
        self.uncertain = None
        self.account_next = 0
        self.method_next = {}
        self.account_hold = 0  # None represents indefinite hold requiring external qualification
        self.observed_at = 0
        self.clock_fault = False
        self.generation = 0
        self.sales_since_stop = 0

    def _authorize_account(self, account):
        return self.qualified is True and type(account) is UUID and account == self.account

    def _tick(self, now):
        if self.clock_fault or type(now) is not int or now < self.observed_at:
            self.clock_fault = True
            return False
        self.observed_at = now
        if self.active is not None and now >= self.active.expires:
            # Expired lease is NOT proof an external request stopped. No new
            # claims until an independently verified quiescence handshake.
            self.uncertain, self.active = self.active, None
        for lane in self.pending.values():
            # Expired attempts are not requeued and remain in dedupe ledger.
            while lane and now >= lane[0].expires:
                self.expired.add(lane.popleft().request.operation_id)
        return True

    def enqueue(self, request, now):
        with self.lock:
            if type(request) is not Request or not self._authorize_account(request.account):
                return "off"
            if (type(request.actor) is not str or request.actor not in METHODS or type(request.method) is not str
                    or request.method not in METHODS[request.actor]
                    or type(request.operation_id) is not UUID or not request.operation_id.int):
                return "denied"
            if not self._tick(now):
                return "off"
            if self.account_hold is None or self.uncertain is not None:
                return "held"
            if request.operation_id in self.seen:
                return "duplicate"
            # Bound and fail closed rather than silently evict idempotency records.
            if self.seen_count[request.actor] >= self.seen_limit:
                return "ledger_full"
            lane = self.pending[request.actor]
            if len(lane) >= self.lane_limit:
                return "lane_full"
            lane.append(Pending(request, now, now+self.queue_ttl, METHODS[request.actor][request.method]))
            self.seen[request.operation_id] = request.actor
            self.seen_count[request.actor] += 1
            return "queued"

    def _first_eligible(self, actor, now):
        # Wait only for this method group; an unrelated eligible request can
        # progress instead of blocking the entire queue.
        return next((p for p in self.pending[actor] if self.method_next.get(p.bucket, 0) <= now),
                    None)

    def claim(self, account, now):
        with self.lock:
            if not self._authorize_account(account) or not self._tick(now):
                return "off", None
            if (self.uncertain is not None or self.account_hold is None
                    or now < self.account_hold):
                return "held", None
            if self.active is not None or now < self.account_next:
                return "waiting", None
            sales, stop = self._first_eligible(SALES, now), self._first_eligible(STOP, now)
            if sales is None and stop is None:
                return "waiting", None
            # Bounded priority for Sales when both lanes eligible. Under
            # sustained eligible traffic: at most 3 Sales admissions between
            # stop-list admissions, at most 1 stop-list between Sales.
            chosen = stop if stop is not None and (sales is None or self.sales_since_stop >= 3) else sales
            self.pending[chosen.request.actor].remove(chosen)
            if chosen.request.actor == STOP:
                self.sales_since_stop = 0
            else:
                self.sales_since_stop = min(3, self.sales_since_stop+1)
            self.generation += 1
            self.active = Lease(chosen.request, self.generation, now+self.lease_seconds)
            self.account_next = now+self.account_gap
            self.method_next[chosen.bucket] = now+self.bucket_gap
            return "claimed", self.active

    def finish(self, account, lease, now, *, outcome, confirmed_quiescent, retry_after=None):
        with self.lock:
            if not self._authorize_account(account) or type(lease) is not Lease:
                return "off"
            # Reject stale/foreign owners without allowing them to change clock,
            # account cooldown, row state or the current lease.
            if self.active != lease and self.uncertain != lease:
                return "not_owner"
            if not self._tick(now):
                return "off"
            if outcome == "rate_limited" and lease.owner not in self.rate_feedback:
                self.rate_feedback.add(lease.owner)
                if (type(retry_after) not in (int,float) or retry_after < 0
                        or (type(retry_after) is float and not isfinite(retry_after))):
                    retry_after = None
                indefinite, secs = backoff(retry_after)
                self.account_hold = (None if indefinite or self.account_hold is None else
                                     max(self.account_hold, now+secs))
            if outcome == "credential_denied":
                self.qualified = False
                return "off"
            # Exact late 429 still contributes to account hold, but a late reply
            # never releases an expired/uncertain fence.
            if self.active != lease:
                return "held"
            # Unknown outcome/transport timeout/nonquiescence blocks the
            # account rather than permitting overlapping external requests.
            if confirmed_quiescent is not True or outcome not in (
                    "ok", "rejected", "rate_limited", "unavailable", "credential_denied"):
                self.uncertain, self.active = self.active, None
                return "held"
            self.active = None
            # No requeue on any result, including 429 or transient error.
            return outcome

    def resolve_uncertain(self, account, lease, now, *, quiescence_proven=False):
        with self.lock:
            if (not self._authorize_account(account) or self.uncertain != lease
                    or lease is None or quiescence_proven is not True):
                return "held"
            if not self._tick(now):
                return "off"
            self.uncertain = None  # preserve cooldown; never replay the prior operation
            return "cleared"


ACCOUNT = UUID(int=1)
FOREIGN = UUID(int=2)
ORG_READ = "/api/1/organizations"
GROUP_READ = "/api/1/terminal_groups"
STOP_READ = "/api/1/stop_lists"
SALES_READ = "/api/reporting/v1/olap/get"


def req(n, actor=SALES, method=SALES_READ, account=ACCOUNT):
    return Request(account, actor, method, UUID(int=100+n))


def replace_actor(request, actor):
    return Request(request.account, actor, ORG_READ, request.operation_id)


def gate(**kwargs):
    return LabGate(ACCOUNT, qualified=True, **kwargs)


class StopListsSharedAdmissionLab(unittest.TestCase):
    def test_default_and_unknown_key_off(self):
        off = LabGate(ACCOUNT)
        self.assertEqual("off", off.enqueue(req(1), 0))
        self.assertEqual(("off", None), off.claim(ACCOUNT, 0))
        ready = gate()
        self.assertEqual("off", ready.enqueue(req(2,account=FOREIGN), 1000))
        self.assertEqual(("off", None), ready.claim(FOREIGN, 1000))
        self.assertEqual(0, ready.observed_at)
        self.assertEqual("queued", ready.enqueue(req(3), 0))

    def test_stoplist_allowlist_read_only_and_rejections_do_not_consume_quota(self):
        m = gate()
        for i, method in enumerate(("/api/1/stop_lists/add", "/api/1/stop_lists/remove",
                                    "/api/1/stop_lists/clear", "/api/1/stop_lists/check",
                                    "/api/1/terminal_groups/awake", "/api/1/webhooks/settings",
                                    "/api/1/webhooks/update_settings", "/api/v2/access_token",
                                    SALES_READ, "https://invalid.example/api/1/stop_lists"), 1):
            self.assertEqual("denied", m.enqueue(req(i,STOP,method), 1000))
        self.assertEqual(0, m.observed_at)
        self.assertFalse(m.seen)
        self.assertEqual("queued", m.enqueue(req(30), 0))
        self.assertEqual("claimed", m.claim(ACCOUNT,0)[0])

    def test_single_lease_concurrent_claim_and_exact_fence(self):
        m = gate()
        m.enqueue(req(1),0)
        m.enqueue(req(2,STOP,STOP_READ),0)
        with ThreadPoolExecutor(12) as pool:
            outcomes = list(pool.map(lambda _:m.claim(ACCOUNT,0), range(30)))
        claimed = [lease for status, lease in outcomes if status == "claimed"]
        self.assertEqual(1,len(claimed))
        active = claimed[0]
        self.assertEqual("off",m.finish(FOREIGN, active,1,outcome="ok",confirmed_quiescent=True))
        self.assertEqual("not_owner",m.finish(ACCOUNT,Lease(active.request,999,active.expires),1000,
                                               outcome="ok",confirmed_quiescent=True))
        self.assertEqual("ok",m.finish(ACCOUNT,active,1,outcome="ok",confirmed_quiescent=True))
        self.assertEqual(("waiting", None),m.claim(ACCOUNT,4))
        status, next_lease = m.claim(ACCOUNT,5)
        self.assertEqual("claimed",status)
        self.assertNotEqual(active.owner,next_lease.owner)
        self.assertEqual("not_owner",m.finish(ACCOUNT,active,6,outcome="ok",confirmed_quiescent=True))

    def test_fairness_sales_and_stoplist_continuous_eligible(self):
        m = gate(account_gap=1,bucket_gap=1)
        for i in range(12):
            m.enqueue(req(i+1),0)
            m.enqueue(req(i+101,STOP,STOP_READ),0)
        observed = []
        for tick in range(16):
            mode, lease = m.claim(ACCOUNT,tick)
            self.assertEqual("claimed",mode)
            observed.append(lease.request.actor)
            self.assertEqual("ok",m.finish(ACCOUNT,lease,tick,outcome="ok",confirmed_quiescent=True))
        self.assertEqual([SALES,SALES,SALES,STOP]*4,observed)

    def test_method_group_shared_with_sales_but_independent_report_progress(self):
        m = gate()
        m.enqueue(req(1,SALES,ORG_READ),0)
        m.enqueue(req(2,STOP,GROUP_READ),0)
        m.enqueue(req(3),0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual(ORG_READ,lease.request.method)
        m.finish(ACCOUNT,lease,1,outcome="ok",confirmed_quiescent=True)
        _, lease2 = m.claim(ACCOUNT,5)
        self.assertEqual(SALES_READ,lease2.request.method)
        m.finish(ACCOUNT,lease2,6,outcome="ok",confirmed_quiescent=True)
        self.assertEqual(("waiting",None),m.claim(ACCOUNT,29))
        _, lease3 = m.claim(ACCOUNT,30)
        self.assertEqual(GROUP_READ,lease3.request.method)

    def test_busy_or_rejected_stoplist_lane_does_not_consume_sales_slots(self):
        m = gate(lane_limit=2)
        for i in range(2):
            self.assertEqual("queued",m.enqueue(req(i+1,STOP,STOP_READ),0))
        self.assertEqual("lane_full",m.enqueue(req(3,STOP,STOP_READ),0))
        self.assertEqual("queued",m.enqueue(req(4),0))
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual(SALES,lease.request.actor)

    def test_429_cooldown_shared_no_requeue(self):
        m = gate()
        a,b = req(1),req(2,STOP,STOP_READ)
        m.enqueue(a,0)
        m.enqueue(b,0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual("rate_limited",m.finish(ACCOUNT,lease,1,outcome="rate_limited",
                                                 confirmed_quiescent=True,retry_after=123))
        self.assertEqual(("held",None),m.claim(ACCOUNT,123))
        self.assertEqual("duplicate",m.enqueue(a,123))
        _, next_lease = m.claim(ACCOUNT,124)
        self.assertEqual(b,next_lease.request)

    def test_429_default_pause_and_high_retry_after_hold(self):
        for retry, expected in ((None,61),(-1,61),(float("nan"),61),(1,61),(100000,None)):
            with self.subTest(retry=retry):
                m = gate()
                m.enqueue(req(1),0)
                _, lease = m.claim(ACCOUNT,0)
                m.finish(ACCOUNT,lease,1,outcome="rate_limited",confirmed_quiescent=True,retry_after=retry)
                self.assertEqual(expected,m.account_hold)

    def test_429_holds_even_if_outcome_not_quiescent(self):
        m = gate()
        m.enqueue(req(1),0)
        m.enqueue(req(2,STOP,STOP_READ),0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual("held",m.finish(ACCOUNT,lease,1,outcome="rate_limited",
                                         confirmed_quiescent=False,retry_after=120))
        self.assertEqual(121,m.account_hold)
        self.assertEqual("cleared",m.resolve_uncertain(ACCOUNT,lease,2,quiescence_proven=True))
        self.assertEqual(("held",None),m.claim(ACCOUNT,120))
        self.assertEqual("claimed",m.claim(ACCOUNT,121)[0])

    def test_lease_expiry_does_not_authorize_overlap(self):
        m = gate()
        m.enqueue(req(1),0)
        m.enqueue(req(2,STOP,STOP_READ),0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual(("held",None),m.claim(ACCOUNT,12))
        self.assertEqual(("held",None),m.claim(ACCOUNT,100))
        self.assertEqual("held",m.resolve_uncertain(ACCOUNT,lease,100,quiescence_proven=False))
        self.assertEqual("held",m.resolve_uncertain(ACCOUNT,Lease(lease.request,999,lease.expires),
                                                   100,quiescence_proven=True))
        self.assertEqual("cleared",m.resolve_uncertain(ACCOUNT,lease,100,quiescence_proven=True))
        self.assertEqual("claimed",m.claim(ACCOUNT,100)[0])

    def test_unknown_outcome_blocks_account_no_retry(self):
        m = gate()
        a = req(1)
        m.enqueue(a,0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual("held",m.finish(ACCOUNT,lease,1,outcome="driver_error",confirmed_quiescent=True))
        self.assertEqual(("held",None),m.claim(ACCOUNT,30))
        self.assertEqual("cleared",m.resolve_uncertain(ACCOUNT,lease,30,quiescence_proven=True))
        self.assertEqual("duplicate",m.enqueue(a,30))

    def test_credential_denial_stops_both_lanes(self):
        m = gate()
        m.enqueue(req(1),0)
        m.enqueue(req(2,STOP,STOP_READ),0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual("off",m.finish(ACCOUNT,lease,1,outcome="credential_denied",
                                        confirmed_quiescent=True))
        self.assertEqual(("off",None),m.claim(ACCOUNT,100))
        self.assertEqual("off",m.enqueue(req(3),100))

    def test_rejected_application_operation_is_not_retried_and_other_lane_runs(self):
        m = gate()
        a,b = req(1,STOP,STOP_READ),req(2)
        m.enqueue(a,0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual("rejected",m.finish(ACCOUNT,lease,1,outcome="rejected",confirmed_quiescent=True))
        self.assertEqual("duplicate",m.enqueue(a,1))
        m.enqueue(b,1)
        _, next_lease = m.claim(ACCOUNT,5)
        self.assertEqual(b,next_lease.request)

    def test_pending_expiration_and_dedupe_never_silent_eviction(self):
        m = gate(queue_ttl=10,seen_limit=2)
        a,b = req(1),req(2,STOP,STOP_READ)
        m.enqueue(a,0)
        self.assertEqual(("waiting",None),m.claim(ACCOUNT,10))
        self.assertIn(a.operation_id,m.expired)
        self.assertEqual("duplicate",m.enqueue(a,10))
        self.assertEqual("queued",m.enqueue(req(3),10))
        self.assertEqual("ledger_full",m.enqueue(req(4),10))
        # Deduplication cap is isolated by lane. Older Sales rows do not consume
        # the stop-list lane's admission or replay ledger.
        self.assertEqual("queued",m.enqueue(b,10))
        self.assertEqual("duplicate",m.enqueue(replace_actor(a, STOP),10))
        self.assertEqual(SALES,m.claim(ACCOUNT,10)[1].request.actor)

    def test_clock_rollback_fails_closed(self):
        m = gate()
        m.enqueue(req(1),50)
        self.assertEqual(("off",None),m.claim(ACCOUNT,49))
        self.assertEqual(("off",None),m.claim(ACCOUNT,100))

    def test_exact_late_429_after_expiry_preserves_account_pause(self):
        m = gate()
        m.enqueue(req(1),0)
        m.enqueue(req(2,STOP,STOP_READ),0)
        _, lease = m.claim(ACCOUNT,0)
        self.assertEqual(("held",None),m.claim(ACCOUNT,12))
        self.assertEqual("held",m.finish(ACCOUNT,lease,20,outcome="rate_limited",
                                         confirmed_quiescent=True,retry_after=100))
        self.assertEqual(120,m.account_hold)
        # Repeated result neither extends the hold nor resurrects the request.
        self.assertEqual("held",m.finish(ACCOUNT,lease,21,outcome="rate_limited",
                                         confirmed_quiescent=True,retry_after=100))
        self.assertEqual(120,m.account_hold)
        self.assertEqual("cleared",m.resolve_uncertain(ACCOUNT,lease,21,quiescence_proven=True))
        self.assertEqual(("held",None),m.claim(ACCOUNT,119))
        self.assertEqual("claimed",m.claim(ACCOUNT,120)[0])

    def test_unknown_actor_does_not_consume_queue_or_time(self):
        m = gate()
        self.assertEqual("denied",m.enqueue(req(1,actor="unknown"),50))
        self.assertEqual(0,m.observed_at)
        self.assertEqual("queued",m.enqueue(req(2),0))
        self.assertEqual("claimed",m.claim(ACCOUNT,0)[0])

    def test_stoplist_replay_ledger_cannot_exhaust_sales_lane(self):
        m = gate(queue_ttl=1,seen_limit=1)
        self.assertEqual("queued",m.enqueue(req(1,STOP,STOP_READ),0))
        self.assertEqual(("waiting",None),m.claim(ACCOUNT,1))
        self.assertEqual("ledger_full",m.enqueue(req(2,STOP,STOP_READ),1))
        self.assertEqual("queued",m.enqueue(req(3),1))
        self.assertEqual(SALES,m.claim(ACCOUNT,1)[1].request.actor)


if __name__ == "__main__":
    unittest.main()
