"""Only reconciled iiko payment counts may back mobile Sales check shares."""

import asyncio
from datetime import date
from decimal import Decimal

import pytest

from scripts import check_iiko_sales_access as access
from utils import iiko_sales as iiko, iiko_sales_worker as worker

DAY = date(2026, 12, 11)
RMS = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
BASE = {iiko.DAY_FIELD: DAY.isoformat(), iiko.DEPARTMENT_ID: RMS, "OpenHour": 10}
CARD = iiko.RestaurantCard("a", "Беляево", "БЛ")
PAYMENTS = [("Карта", Decimal("12.35")), ("Наличные", Decimal("8.05"))]


def _provider(monkeypatch, scenario, elapsed=0):
    labels = [(iiko.DAY_FIELD, "Учётный день"), (iiko.DEPARTMENT_ID, "Подразделение"),
              (iiko.NET_FIELD, "Выручка"), ("OpenHour", "Час открытия"),
              ("Payment", "Способ оплаты"), ("Test.Receipts", "Количество чеков"),
              ("Test.Discounts", "Сумма скидок")]
    cols = [{"name": field, "displayName": label, "canGroup": True, "canFilter": True,
             "canAggregate": True} for field, label in labels]
    calls = []

    def req(opener, idx, payload, token=None, **options):
        if idx == 0:
            return {"token": "test-token"}
        if idx == 4:
            return [{"children": [{"type": "DEPARTMENT", "name": CARD.name,
                                   "code": CARD.code, "iikoUid": RMS}]}]
        if idx == 2:
            return cols
        assert idx == 3 and payload["filters"][-1]["values"] == [RMS]
        calls.append((payload, options["timeout"]))
        if len(calls) == 1:
            rows = [{**BASE, "Payment": label, iiko.NET_FIELD: amount} for label, amount in PAYMENTS]
            if scenario in {"zero_unpaid", "nonzero_unpaid"}:
                rows.append({**BASE, "OpenHour": 11, "Payment": "Без оплаты", iiko.NET_FIELD: 0})
            return {"data": rows}
        if len(calls) == 2:
            assert "Payment" not in payload["groupByRowFields"]
            if scenario == "hourly_unavailable":
                raise access.ProbeError("hourly report failed")
            rows = [{**BASE, iiko.NET_FIELD: Decimal("20.40"), "Test.Receipts": 3,
                     "Test.Discounts": Decimal("3.50")}]
            if scenario in {"zero_unpaid", "nonzero_unpaid"}:
                rows.append({**BASE, "OpenHour": 11, iiko.NET_FIELD: 0, "Test.Receipts": 0,
                             "Test.Discounts": 0})
            return {"data": rows}
        assert len(calls) == 3 and options["timeout"] == 7
        assert payload["groupByRowFields"] == calls[0][0]["groupByRowFields"]
        assert payload["aggregateFields"] == [iiko.NET_FIELD, "Test.Receipts"]
        assert payload["filters"] == calls[0][0]["filters"]
        if scenario == "provider_unavailable":
            raise access.ProbeError("payment report failed")
        rows = [{**BASE, "Payment": label, iiko.NET_FIELD: amount, "Test.Receipts": count}
                for (label, amount), count in zip(PAYMENTS, (2, 1))]
        if scenario == "split":
            rows[1]["Test.Receipts"] = 2
        if scenario == "missing":
            rows.pop()
        if scenario == "duplicate":
            rows.append(rows[1].copy())
        if scenario == "bad_count":
            rows[1]["Test.Receipts"] = True
        if scenario == "wrong_scope":
            rows[1][iiko.DEPARTMENT_ID] = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca2"
        if scenario == "wrong_turnover":
            rows[0][iiko.NET_FIELD] += Decimal("0.01")
            rows[1][iiko.NET_FIELD] -= Decimal("0.01")
        if scenario == "wrong_date":
            rows[1][iiko.DAY_FIELD] = "2026-12-09"
        if scenario in {"zero_unpaid", "nonzero_unpaid"}:
            rows.append({**BASE, "OpenHour": 11, "Payment": "Без оплаты", iiko.NET_FIELD: 0,
                         "Test.Receipts": 0 if scenario == "zero_unpaid" else 1})
        return {"data": rows}

    monkeypatch.setattr(access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(access, "cached_manual_report_columns", lambda values: cols)
    monkeypatch.setattr(access, "iiko_request", req)
    # Start to hourly report is 43s; after it, elapsed is the supplied value.
    clock = iter((0, 43, elapsed))
    monkeypatch.setattr(iiko.time, "monotonic", lambda: next(clock, elapsed))
    return calls


@pytest.mark.parametrize("scenario,enabled,request_count,expected", [
    ("valid", False, 2, [None, None]),
    ("valid", True, 3, [2, 1]),
    ("zero_unpaid", True, 3, [2, 1]),
    ("nonzero_unpaid", True, 3, [None, None]),
    ("split", True, 3, [None, None]),
    ("missing", True, 3, [None, None]),
    ("duplicate", True, 3, [None, None]),
    ("bad_count", True, 3, [None, None]),
    ("wrong_scope", True, 3, [None, None]),
    ("wrong_turnover", True, 3, [None, None]),
    ("wrong_date", True, 3, [None, None]),
    ("provider_unavailable", True, 3, [None, None]),
    ("hourly_unavailable", True, 2, [None, None]),
    ("expired_budget", True, 2, [None, None]),
])
def test_channel_count_request_requires_opt_in_and_verified_totals(
        monkeypatch, scenario, enabled, request_count, expected):
    calls = _provider(monkeypatch, scenario, elapsed=48 if scenario == "expired_budget" else 47)
    monkeypatch.setenv(iiko.CARD_METRICS_ENV, "true")
    monkeypatch.setenv(iiko.CARD_CHANNEL_CHECKS_ENV, "true" if enabled else "false")
    rows = iiko.fetch_card_sales(CARD, DAY, opener=object())[DAY]
    assert len(calls) == request_count
    assert [row["payment_method"] for row in rows] == [label for label, _amount in PAYMENTS]
    assert [row.get("iiko_verified_payment_checks") for row in rows] == expected
    assert sum(row["total_amount"] for row in rows) == Decimal("20.40")
    assert [row.get("iiko_hour_checks_contribution") for row in rows] == (
        [None, None] if scenario == "hourly_unavailable" else [3, 0])


def test_writer_ignores_unverified_counts_and_retains_only_safe_fallback():
    class FakeConnection:
        def __init__(self):
            self.fingerprint = None
            self.rows = []

        async def fetchrow(self, sql, *args):
            if self.fingerprint is not None:
                return {"import_id": 7, "fingerprint": self.fingerprint}

        async def fetchval(self, sql, *args):
            if "IS DISTINCT FROM" in sql:
                return False
            if "SELECT EXISTS" in sql:
                return bool(self.rows)
            if "INSERT INTO sales_imports" in sql:
                return 7
            raise AssertionError(sql)

        async def execute(self, sql, *args):
            if "INSERT INTO sales_iiko_snapshots" in sql:
                self.fingerprint = args[3]
            if "SET fingerprint=" in sql:
                self.fingerprint = args[2]

    conn = FakeConnection()

    async def save(_conn, _import_id, _key, rows):
        conn.rows = rows

    async def scenario():
        raw = [dict(opening_hour=10, payment_method=label, total_amount=amount,
                    check_count=100, iiko_hour_checks_contribution=checks,
                    iiko_hour_discount_contribution=discount)
               for (label, amount), checks, discount in zip(PAYMENTS, (3, 0), ("3.50", "0"))]
        async def store(rows):
            return await worker._store_snapshot(conn, CARD.restaurant_key, DAY, rows, save)
        assert await store(raw) == "imported"
        assert [row.get("check_count") for row in conn.rows] == [None, None]
        verified = [row | {"iiko_verified_payment_checks": count}
                    for row, count in zip(raw, (2, 1))]
        assert await store(verified) == "imported"
        assert [row["check_count"] for row in conn.rows] == [2, 1]
        assert [row["quantity"] for row in conn.rows] == [None, None]
        assert await store(raw) == "unchanged"
        assert [row["check_count"] for row in conn.rows] == [2, 1]
        rejected = [row | {"iiko_payment_checks_rejected": True} for row in raw]
        assert await store(rejected) == "imported"
        assert [row.get("check_count") for row in conn.rows] == [None, None]
        assert [row["iiko_hour_checks_contribution"] for row in conn.rows] == [3, 0]
        # Neither payment row from an incomplete hour can carry a count.
        partial = verified + [
            row | {"opening_hour": 11, "iiko_hour_checks_contribution": count}
            for row, count in zip(raw, (4, 0))
        ]
        partial[2]["iiko_verified_payment_checks"] = 4
        assert await store(partial) == "imported"
        assert [row.get("check_count") for row in conn.rows] == [2, 1, None, None]
        assert sum(row["iiko_hour_checks_contribution"] for row in conn.rows) == 7
        assert await store(partial) == "unchanged"

    asyncio.run(scenario())

def test_closed_day_diagnostic_requires_no_import_flag_and_returns_verified_total(monkeypatch):
    monkeypatch.delenv(iiko.CARD_METRICS_ENV, raising=False)
    monkeypatch.delenv(iiko.CARD_CHANNEL_CHECKS_ENV, raising=False)
    calls = _provider(monkeypatch, "valid", elapsed=47)
    result = iiko.preview_channel_checks(CARD.name, CARD.code, DAY, opener=object())
    assert len(calls) == 3
    assert result["result"] == "matched"
    assert result["channel_checks"] == "matched"
    assert result["verified_checks"] == 3
    assert result["verified_payment_rows"] == 2
    assert all(call[0]["filters"][0]["from"] == DAY.isoformat()
               and call[0]["filters"][0]["to"] == "2026-12-12" for call in calls)
