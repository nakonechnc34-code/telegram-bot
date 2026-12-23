import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from scripts.sales_iiko_history import split_range
from utils import iiko_sales as iiko, iiko_sales_history as history


DAY = date(2026, 11, 1)
DAYS = (DAY, DAY + timedelta(days=1), DAY + timedelta(days=2))
CARD = iiko.RestaurantCard("a", "Точка", "К")


class Clock:
    @staticmethod
    def now(tz):
        return datetime(2026, 12, 4, tzinfo=tz)


class FakeDB:
    def __init__(self):
        self.reads = 0
        self.commands = []

    @asynccontextmanager
    async def acquire(self):
        yield self

    @asynccontextmanager
    async def transaction(self):
        yield

    async def fetch(self, sql, *args):
        self.reads += 1
        return [{"sale_date": d} for d in DAYS[:self.reads]]

    async def fetchval(self, sql, *args):
        return None if 'rate_limited' in sql else True

    async def execute(self, sql, *args):
        self.commands.append(sql)


@pytest.mark.parametrize("apply", [False, True])
def test_gap_only_preview_and_write_preserve_racing_excel(monkeypatch, apply):
    db = FakeDB()
    writes = []
    recalcs = []

    def external(card, start, end):
        assert (card, start, end) == (CARD, DAYS[0], DAYS[-1])
        return {day: [{"opening_hour": 11, "payment_method": "Карта", "total_amount": 1}] for day in DAYS}

    async def write(conn, key, day, rows, save_records):
        writes.append(day)
        return "imported"

    async def recalc(conn, key, *, sale_dates):
        recalcs.append((key, sale_dates))

    monkeypatch.setattr(history, "_store_snapshot", write)
    result = asyncio.run(history.history_batch(db, CARD, DAYS[0], DAYS[-1], apply=apply, fetch=external,
                                               save_records=None, recalc_summary=recalc, clock=Clock))
    if apply:
        assert result == dict(zip(DAYS, ["existing", "existing", "imported"]))
        assert writes == [DAYS[-1]] and recalcs == [("a", [DAYS[-1]])]
        assert any("advisory_xact_lock" in sql for sql in db.commands)
    else:
        assert result == dict(zip(DAYS, ["existing", "available", "available"]))
        assert not writes and not recalcs and not db.commands


def test_history_window_never_overlaps_live_days():
    with pytest.raises(iiko.SyncError):
        history.history_days(date(2026, 12, 1), date(2026, 12, 3), Clock.now(None).date())
    with pytest.raises(iiko.SyncError):
        history.history_days(DAY, DAY + timedelta(days=7), Clock.now(None).date())
    end = DAY + timedelta(days=7)
    assert list(split_range(DAY, end)) == [(DAY, end - timedelta(days=1)), (end, end)]


def test_range_fetch_returns_intermediate_empty_dates(monkeypatch):
    def external(opener, name, code, first, last, *, breakdown):
        assert (first, last, breakdown) == (DAYS[0], DAYS[-1], True)
        return None, {day: [] for day in DAYS}

    monkeypatch.setattr(iiko, "_fetch_revenue", external)
    assert iiko.fetch_card_sales_range(CARD, DAYS[0], DAYS[-1], opener=object()) == {day: [] for day in DAYS}
    with pytest.raises(iiko.SyncError):
        iiko.fetch_card_sales_range(CARD, DAY, DAY + timedelta(days=7), opener=object())

def test_archive_inventory_separates_saved_protected_and_gaps_without_iiko():
    class InventoryDB(FakeDB):
        async def fetch(self, sql, keys, start, end):
            assert sql == history._INVENTORY and keys == ["a", "b"]
            assert (start, end) == (DAYS[0], DAYS[-1])
            return [
                {"restaurant_key": "a", "sale_date": DAYS[0], "has_records": True},
                {"restaurant_key": "a", "sale_date": DAYS[1], "has_records": False},
            ]
        async def execute(self, *_):
            raise AssertionError("inventory must not write")

    result = asyncio.run(history.history_inventory(InventoryDB(), ["b", "a"], DAYS[0], DAYS[-1], clock=Clock))
    assert result == {
        "a": {"requested_days": 3, "stored_days": 1, "protected_snapshot_days": 1,
              "missing_days": 1, "missing_ranges": [[str(DAYS[2]), str(DAYS[2])]]},
        "b": {"requested_days": 3, "stored_days": 0, "protected_snapshot_days": 0,
              "missing_days": 3, "missing_ranges": [[str(DAYS[0]), str(DAYS[2])]]},
    }
    for first, last in [(DAY - timedelta(days=367), DAY), (DAY, date(2026, 12, 3))]:
        with pytest.raises(iiko.SyncError):
            asyncio.run(history.history_inventory(InventoryDB(), ["a"], first, last, clock=Clock))


def test_history_stops_before_external_request_during_shared_pause():
    class PausedDB(FakeDB):
        async def fetchval(self, sql, *args):
            return Clock.now(None) if "rate_limited" in sql else True

    def unexpected(*_):
        raise AssertionError("provider must not be called")

    with pytest.raises(iiko.SyncError, match="паузы"):
        asyncio.run(history.history_batch(PausedDB(), CARD, DAYS[0], DAYS[-1],
                                         fetch=unexpected, save_records=None, recalc_summary=None, clock=Clock))

def test_preview_totals_keeps_empty_unknown_explicit_zero_and_decimal_separate(monkeypatch):
    end = DAYS[-1] + timedelta(days=1)
    pool = FakeDB()
    def provider(card, first, last, *, stop_on_throttle):
        assert stop_on_throttle and (card, first, last) == (CARD, DAY, end)
        return {
            DAY: [{"total_amount": Decimal("12345.00")}],  # Existing rows cannot be replaced.
            DAYS[1]: [{"total_amount": Decimal("100.10")}, {"total_amount": Decimal("0.20")},
                      {"total_amount": Decimal("-0.05")}],
            DAYS[2]: [],
            end: [{"total_amount": Decimal("0.00")}],
        }
    monkeypatch.setattr(history, "fetch_card_sales_range", provider)
    async def unexpected(*_a, **_kw):
        raise AssertionError("preview cannot write")
    result = asyncio.run(history.history_batch(pool, CARD, DAY, end, preview_totals=True,
                                              save_records=unexpected, recalc_summary=unexpected, clock=Clock))
    assert result == {
        DAY: {"state": "existing", "iiko_turnover": None},
        DAYS[1]: {"state": "available", "iiko_turnover": "100.25"},
        DAYS[2]: {"state": "empty", "iiko_turnover": None},
        end: {"state": "available", "iiko_turnover": "0.00"},
    }
    assert pool.reads == 1 and not pool.commands
    with pytest.raises(iiko.SyncError, match="не допускает запись"):
        asyncio.run(history.history_batch(pool, CARD, DAY, end, preview_totals=True, apply=True,
                                          save_records=unexpected, recalc_summary=unexpected, clock=Clock))
    assert pool.reads == 1 and not pool.commands


def test_preview_totals_stops_on_429_no_writes(monkeypatch):
    from scripts.check_iiko_sales_access import ProbeHTTPError
    pool = FakeDB()
    called = []
    def limited(*args, stop_on_throttle):
        called.append(stop_on_throttle)
        raise ProbeHTTPError("limited", status=429, retry_after=True)
    monkeypatch.setattr(history, "fetch_card_sales_range", limited)
    with pytest.raises(ProbeHTTPError):
        asyncio.run(history.history_batch(pool, CARD, DAY, DAYS[-1], preview_totals=True,
                                          save_records=None, recalc_summary=None, clock=Clock))
    assert called == [True] and pool.reads == 1 and not pool.commands


def test_preview_totals_cli_rejects_multiple_points_or_long_range_before_db(monkeypatch):
    from scripts import sales_iiko_history as cli
    async def forbidden():
        raise AssertionError("invalid scope must not access the database")
    monkeypatch.setattr(cli.db, "init_async_pool", forbidden)
    assert asyncio.run(cli.run(DAY, DAYS[-1], ["a", "b"], False, preview_totals=True)) == 2
    assert asyncio.run(cli.run(DAY, DAY + timedelta(days=7), ["a"], False, preview_totals=True)) == 2
    assert asyncio.run(cli.run(DAY, DAYS[-1], ["a"], True, preview_totals=True)) == 2
