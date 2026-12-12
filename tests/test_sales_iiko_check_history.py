from copy import deepcopy
from datetime import date
from decimal import Decimal
import asyncio
import json

import pytest

from utils import iiko_sales_check_history as backfill
from utils.iiko_sales import RestaurantCard

DAY = date(2026, 12, 11)
CARD = RestaurantCard("one", "Test", "01")


def example():
    return (
        [{"id": 1, "import_id": 17, "payment_method": "Cash", "total_amount": Decimal("12.34"),
          "extra_data": json.dumps({"opening_hour": 11, backfill.HOURLY: 7, "unchanged": "tag"})},
         {"id": 2, "import_id": 17, "payment_method": "Delivery", "total_amount": Decimal("24.40"),
          "extra_data": {"opening_hour": 11, backfill.HOURLY: 0}},
         {"id": 3, "import_id": 17, "payment_method": "Cash", "total_amount": Decimal("63.26"),
          "extra_data": {"opening_hour": 12, backfill.HOURLY: 6}}],
        [{"opening_hour": 11, "payment_method": "Cash", "total_amount": Decimal("12.34"), backfill.VERIFIED: 3},
         {"opening_hour": 11, "payment_method": "Delivery", "total_amount": Decimal("24.40"), backfill.VERIFIED: 4},
         {"opening_hour": 12, "payment_method": "Cash", "total_amount": Decimal("63.26"), backfill.VERIFIED: 6}],
    )


def test_whole_hour_matches_before_annotating_exact_payment_rows():
    saved, remote = example()
    baseline = deepcopy(saved)
    assert backfill._updates(saved, remote) == [(1, 3), (2, 4), (3, 6)]
    assert saved == baseline


def test_real_zero_is_retained_and_existing_check_cannot_be_overwritten():
    saved, remote = example()
    saved[1]["extra_data"]["check_count"] = 0
    remote[0][backfill.VERIFIED] = 7
    remote[1][backfill.VERIFIED] = 0
    assert backfill._updates(saved, remote) == [(1, 7), (3, 6)]
    remote[1][backfill.VERIFIED] = 1
    assert backfill._updates(saved, remote) is None


@pytest.mark.parametrize("defect", ["paid_missing", "saved_missing", "duplicate", "changed_hour",
                                    "kopeck_even_when_total_equal", "unverified_count", "invalid_int"])
def test_any_unverified_payment_or_changed_hour_disqualifies_whole_day(defect):
    saved, remote = example()
    if defect == "paid_missing":
        remote.pop()
    elif defect == "saved_missing":
        saved[1]["extra_data"].pop(backfill.HOURLY)
    elif defect == "duplicate":
        remote.append(dict(remote[0]))
    elif defect == "changed_hour":
        remote[0][backfill.VERIFIED] -= 1
        remote[2][backfill.VERIFIED] += 1
    elif defect == "kopeck_even_when_total_equal":
        remote[0]["total_amount"] += Decimal("0.01")
        remote[1]["total_amount"] -= Decimal("0.01")
    elif defect == "unverified_count":
        remote[1].pop(backfill.VERIFIED)
    else:
        remote[0][backfill.VERIFIED] = True
    assert backfill._updates(saved, remote) is None


def test_windows_cover_sparse_history_once_with_seven_day_provider_bound():
    days = [DAY.replace(day=d) for d in (1, 4, 5, 6, 9, 10, 11)]
    windows = list(backfill._windows(days + [DAY]))
    assert [day for group in windows for day in group] == list(reversed(days))
    assert all(0 <= (x[0] - x[-1]).days <= 6 for x in windows)


class FakeConn:
    def __init__(self, rows, import_id=17):
        self.rows = rows
        self.import_id = import_id
        self.executed = []
        self.updated = []
        self.in_transaction = False

    def transaction(self):
        class Transaction:
            async def __aenter__(inner):
                self.in_transaction = True

            async def __aexit__(inner, *exc):
                self.in_transaction = False
        return Transaction()

    async def execute(self, sql, *args):
        assert self.in_transaction
        self.executed.append(sql)

    async def fetchval(self, sql, *args):
        assert self.in_transaction
        return self.import_id if "FROM sales_iiko_snapshots" in sql else 1

    async def fetch(self, sql, *args):
        assert self.in_transaction and "FOR UPDATE" in sql
        return self.rows

    async def executemany(self, sql, rows):
        assert self.in_transaction
        self.updated.append((sql, rows))


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        class Manager:
            async def __aenter__(inner):
                return self.conn

            async def __aexit__(inner, *exc):
                pass
        return Manager()


@pytest.mark.parametrize("defect", [None, "another_import", "deleted", "already_filled"])
def test_only_missing_extra_data_changes_with_current_source_and_import_write_lock(defect):
    saved, remote = example()
    source_id = 17
    if defect == "another_import":
        saved[-1]["import_id"] = 42
    elif defect == "deleted":
        source_id = None
    elif defect == "already_filled":
        for local, checked in zip(saved, remote):
            if isinstance(local["extra_data"], str):
                local["extra_data"] = json.loads(local["extra_data"])
            local["extra_data"]["check_count"] = checked[backfill.VERIFIED]
    conn = FakeConn(saved, source_id)
    result = asyncio.run(backfill._write_day(FakePool(conn), CARD, DAY, remote))
    assert "pg_advisory_xact_lock(814726,1)" in conn.executed[-1]
    if defect is None:
        assert result == "filled"
        sql, params = conn.updated[0]
        assert "SET extra_data=jsonb_set(extra_data::jsonb,'{check_count}'" in sql
        assert params == [(1, 3, 17, "one", DAY), (2, 4, 17, "one", DAY), (3, 6, 17, "one", DAY)]
    else:
        assert result == ("already" if defect == "already_filled" else "changed")
        assert conn.updated == []


def test_job_covers_candidates_without_rewriting_unconfirmed_days(monkeypatch):
    fetched, saved, paused, sleeps = [], [], [], []
    dates = [DAY.replace(day=d) for d in (11, 9, 3)]

    class SchedulingConnection:
        async def fetch(self, sql, *args):
            if sql == backfill.ACTIVE_CARD_RESTAURANTS:
                return [{"key": "one", "iiko_name": "Test", "iiko_code": "01"}]
            assert sql == backfill._CANDIDATES
            assert args[0] == ["one"] and args[2:] == (None, None)
            return [{"restaurant_key": "one", "sale_date": d, "missing_checks": True, "has_hourly": True} for d in dates] + [
                {"restaurant_key": "one", "sale_date": DAY.replace(day=2), "missing_checks": True, "has_hourly": False}]

    async def read_pause(conn):
        paused.append(True)
        return None

    def provider(card, first, last, **kwargs):
        assert card == CARD and kwargs == {
            "with_metrics": True, "with_channel_checks": True, "stop_on_throttle": True}
        fetched.append((first, last))
        return {day: ([1] if day == DAY else []) for day in dates if first <= day <= last}

    async def sleep_step(n):
        sleeps.append(n)

    async def write(pool, card, day, remote):
        saved.append(day)
        return "filled" if remote else "unconfirmed"

    monkeypatch.setattr(backfill, "active_pause_until", read_pause)
    monkeypatch.setattr(backfill.iiko_sales, "fetch_card_sales_range", provider)
    monkeypatch.setattr(backfill.asyncio, "sleep", sleep_step)
    monkeypatch.setattr(backfill, "_write_day", write)

    async def run():
        job = backfill.Job()
        assert job.start(FakePool(SchedulingConnection()), None, None, 1)
        assert not job.start(FakePool(SchedulingConnection()), None, None, 1)
        await job.task
        assert job.progress == dict(state="finished", candidates=3, filled=1, already=0, changed=0, unconfirmed=2, no_hourly=1)

    asyncio.run(run())
    assert fetched == [(dates[1], dates[0]), (dates[2], dates[2])]
    assert saved == dates and len(paused) == 2 and sleeps == [backfill.REQUEST_GAP]
