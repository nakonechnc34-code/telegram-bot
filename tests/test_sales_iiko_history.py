import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta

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
        return True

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

    async def recalc(conn, key):
        recalcs.append(key)

    monkeypatch.setattr(history, "_store_snapshot", write)
    result = asyncio.run(history.history_batch(db, CARD, DAYS[0], DAYS[-1], apply=apply, fetch=external,
                                               save_records=None, recalc_summary=recalc, clock=Clock))
    if apply:
        assert result == dict(zip(DAYS, ["existing", "existing", "imported"]))
        assert writes == [DAYS[-1]] and recalcs == ["a"]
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
