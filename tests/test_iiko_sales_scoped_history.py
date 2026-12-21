"""Single-restaurant history repair must not read other restaurants from iiko."""
import asyncio
from datetime import datetime, timedelta

from utils import iiko_sales_check_history as history


class FakeConnection:
    def __init__(self, mode):
        self.mode = mode
        self.candidate_keys = None

    async def fetch(self, query, *args):
        if query == history.ACTIVE_CARD_RESTAURANTS:
            cards = [
                {"key": "primary", "iiko_name": "A", "iiko_code": "01"},
                {"key": "other", "iiko_name": "B", "iiko_code": "02"},
            ]
            if self.mode == "duplicate":
                cards.append({"key": "duplicate", "iiko_name": "a", "iiko_code": "01"})
            return cards
        assert query == history._CANDIDATES
        self.candidate_keys = args[0]
        return [{"restaurant_key": key, "sale_date": args[2], "missing_checks": True, "has_hourly": True}
                for key in args[0]]


class FakePool:
    def __init__(self, mode):
        self.conn = FakeConnection(mode)

    def acquire(self):
        return self

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *exc):
        pass


def test_single_restaurant_repair_filters_query_fetch_and_write(monkeypatch):
    fetched, writes = [], []
    day = datetime.now(history.CLOCK).date() - timedelta(days=1)

    async def no_pause(conn):
        return None

    def fetch(card, first, last, **kwargs):
        fetched.append((card.restaurant_key, first, last))
        return {day: []}

    async def write(pool, card, date, rows):
        writes.append((card.restaurant_key, date))
        return "unconfirmed"

    monkeypatch.setattr(history, "active_pause_until", no_pause)
    monkeypatch.setattr(history.iiko_sales, "fetch_card_sales_range", fetch)
    monkeypatch.setattr(history, "_write_day", write)

    async def run():
        pool, job = FakePool("active"), history.Job()
        assert job.start(pool, day, day, 123, restaurant_key="primary")
        await job.task
        assert pool.conn.candidate_keys == ["primary"]
        assert job.progress["state"] == "finished"
        assert job.progress["unconfirmed"] == 1
        for pool, key in [(FakePool("active"), "missing"), (FakePool("duplicate"), "primary")]:
            job = history.Job()
            assert job.start(pool, day, day, 123, restaurant_key=key)
            await job.task
            assert pool.conn.candidate_keys is None
            assert job.progress["state"] == "restaurant_unavailable"

    asyncio.run(run())
    assert fetched == [("primary", day, day)]
    assert writes == [("primary", day)]
