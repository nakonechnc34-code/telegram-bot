import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from routes import sales
from utils import iiko_sales as iiko, iiko_sales_worker as worker

DAY = date(2026, 12, 2)
CARD = iiko.Pilot("a", "Organization.Code", "К", "HourOpen", "PayTypes",
                  "DishDiscountSumInt", "CheckMetric", "DiscountMetric", "Точка", True)
ROW = {iiko.DAY_FIELD: DAY.isoformat(), "Organization": "Точка", "Organization.Code": "К",
       "HourOpen": 13, "PayTypes": "Карта", "DishDiscountSumInt": 12.35, "CheckMetric": 2, "DiscountMetric": 1.15}


def test_worker_second_slot_keeps_moving_while_other_point_is_slow():
    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()
        next_point = asyncio.Event()
        running = set()
        visited = []

        async def sync_point(key):
            running.add(key)
            visited.append(key)
            assert len(running) <= 2
            try:
                if key == "slow":
                    started.set()
                    await release.wait()
                elif key == "next":
                    assert "slow" in running
                    next_point.set()
            finally:
                running.remove(key)

        sweep = asyncio.create_task(worker._run_sweep(("slow", "quick", "next", "last"), sync_point))
        try:
            await asyncio.wait_for(started.wait(), 1)
            await asyncio.wait_for(next_point.wait(), 1)
            assert not sweep.done()
        finally:
            release.set()
            await sweep
        assert visited == ["slow", "quick", "next", "last"]

    asyncio.run(scenario())


@pytest.mark.parametrize("error,expected", [
    (TimeoutError(), False),
    (worker.ProbeHTTPError("test", status=503), False),
    (worker.ProbeHTTPError("test", status=502), False),
    (worker.ProbeHTTPError("test", status=429), True),
    (worker.ProbeHTTPError("test", status=503, retry_after=True), True),
    (worker.ProbeHTTPError("test", status=403), True),
    (iiko.SyncError("test"), True),
])
def test_worker_retains_regular_slot_only_for_bounded_transient_errors(error, expected):
    assert worker._wait_longer_after_provider_error(error) is expected


def test_fast_interval_is_opt_in_for_exactly_one_card():
    assert worker._card_interval("a", "") == 600
    assert worker._card_interval("a", "a") == 60
    assert worker._card_interval("b", "a") == 600
    assert worker._card_interval("a", "", fast_all=True) == 180
    assert worker._card_interval("b", "a", fast_all=True) == 180
    assert worker._MINIMUM_LEASE_SECONDS > worker.FAST_INTERVAL_SECONDS


def test_network_sweep_runs_one_point_at_a_time_and_ramps_up_after_throttle():
    async def scenario():
        clock = [0.0]
        started = []
        active = 0

        async def sleep(seconds):
            clock[0] += seconds

        pacer = worker._StartPacer(clock=lambda: clock[0], sleep=sleep)

        async def job(key):
            nonlocal active
            active += 1
            assert active == 1
            await pacer.wait()
            started.append((key, clock[0]))
            # Let another task run; a concurrent sweep would violate the assertion.
            await asyncio.sleep(0)
            if key == "limit":
                pacer.failed(status=429, limited=True)
            else:
                pacer.succeeded()
            active -= 1

        await worker._run_sweep(("a", "b", "c", "limit"), job, serial=True)
        assert [t for _, t in started] == [0, 25, 41, 51]
        # The existing PostgreSQL deadline gate forbids network starts until then.
        clock[0] += 1800
        await worker._run_sweep(("probe", "e", "f", "g"), job, serial=True)
        assert [t for _, t in started[-4:]] == [1851, 1876, 1892, 1902]

    asyncio.run(scenario())


def test_network_backs_off_after_three_transient_errors_or_a_failed_recovery_probe():
    async def scenario():
        clock = [0.0]

        async def sleep(seconds):
            clock[0] += seconds

        pacer = worker._StartPacer(clock=lambda: clock[0], sleep=sleep)
        for _ in range(2):
            await pacer.wait()
            pacer.succeeded()
        starts = []
        for status in (502, 503, 503, 503, 200, 200, 200):
            await pacer.wait()
            starts.append(clock[0])
            if status == 200:
                pacer.succeeded()
            else:
                pacer.failed(status=status)
        assert starts == [41, 51, 61, 151, 241, 266, 282]

    asyncio.run(scenario())


@pytest.mark.parametrize("header,seconds", [
    ("120", 120), ("Thu, 01 Jan 1970 00:01:40 GMT", 50),
    ("Thu, 01 Jan 1970 00:00:20 GMT", 0), ("invalid", None), (None, None),
])
def test_retry_after_parses_seconds_and_http_date(header, seconds):
    from scripts.check_iiko_sales_access import _retry_after_seconds
    assert _retry_after_seconds(header, now=50) == seconds


def test_card_import_and_preview_share_the_same_scoped_revenue_report(monkeypatch):
    card = iiko.RestaurantCard("a", "Точка", "К")
    previous_day = DAY - timedelta(days=1)
    calls = []
    columns = [
        {"name": iiko.DAY_FIELD, "canGroup": True, "canFilter": True},
        {"name": "Department", "canGroup": True, "canFilter": True},
        {"name": "HourOpen", "displayName": "Час открытия", "canGroup": True},
        {"name": "PayTypes", "displayName": "Типы оплат", "canGroup": True},
        {"name": iiko.NET_FIELD, "canAggregate": True},
    ]
    report_rows = [
        {iiko.DAY_FIELD: DAY.isoformat(), "Department": card.name, "HourOpen": 12,
         "PayTypes": "Карта", iiko.NET_FIELD: Decimal("123.20")},
        {iiko.DAY_FIELD: DAY.isoformat(), "Department": card.name, "HourOpen": 13,
         "PayTypes": "Наличные", iiko.NET_FIELD: Decimal("3.01")},
    ]
    previous_row = report_rows[0] | {iiko.DAY_FIELD: previous_day.isoformat(), iiko.NET_FIELD: Decimal("0.40")}
    departments = [{"type": "DEPARTMENT", "name": card.name, "code": card.code}]

    def request(opener, method, body, token=None, *, timeout):
        if method == 0:
            return {"token": "synthetic-token"}
        if method == 4:
            return [{"children": departments}]
        assert method == 3
        calls.append(body)
        return {"data": report_rows + ([previous_row] if body["filters"][0]["from"] == previous_day.isoformat() else [])}

    monkeypatch.setattr(iiko.access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(iiko.access, "cached_manual_report_columns", lambda values: None)
    monkeypatch.setattr(iiko.access, "iiko_request", request)
    monkeypatch.setattr(iiko.access, "sales_report_columns", lambda *args, **kwargs: columns)
    preview = iiko.preview_payment_revenue(*card.identity, DAY, opener=object())
    snapshots = iiko.fetch_card_sales(card, DAY, opener=object())
    assert preview.revenue == "126.21"
    assert snapshots[DAY] == [
        {"sale_date": DAY, "opening_hour": 12, "payment_method": "Карта", "total_amount": Decimal("123.20")},
        {"sale_date": DAY, "opening_hour": 13, "payment_method": "Наличные", "total_amount": Decimal("3.01")},
    ]
    assert snapshots[previous_day][0]["total_amount"] == Decimal("0.40")
    assert calls[1] == (calls[0] | {"filters": [
        calls[0]["filters"][0] | {"from": previous_day.isoformat()},
        {"name": "Department", "filterType": "IncludeValues", "values": [card.name]},
    ]})
    assert calls[1]["groupByRowFields"] == [iiko.DAY_FIELD, "Department", "HourOpen", "PayTypes"]
    assert calls[1]["aggregateFields"] == [iiko.NET_FIELD]
    reference = [{"payment_method": row["payment_method"], "total_amount": row["total_amount"],
                  "extra_data": {"opening_hour": row["opening_hour"]}} for row in snapshots[DAY]]
    assert iiko.compare_preview_revenue(reference, preview.rows)["status"] == "matched"
    reference[0]["extra_data"]["opening_hour"] = 14
    assert iiko.compare_preview_revenue(reference, preview.rows)["status"] == "different"
    previous_row.update(PayTypes="Без оплаты", DishDiscountSumInt=0)
    assert iiko.fetch_card_sales(card, DAY, opener=object())[previous_day] == []
    departments.append({"type": "DEPARTMENT", "name": card.name.lower(), "code": "ДР"})
    with pytest.raises(iiko.SyncError, match="Запрос выручки не отправлен"):
        iiko.fetch_card_sales(card, DAY, opener=object())
    assert len(calls) == 3


def test_resolve_from_live_columns_and_check_scope(monkeypatch):
    labels = {"HourOpen": "Час открытия", "PayTypes": "Тип оплаты",
              "CheckMetric": "Количество чеков", "DiscountMetric": "Сумма скидки"}
    columns = [
        {"name": name, "displayName": labels.get(name, ""), "canGroup": name in CARD.groups,
         "canAggregate": name in CARD.aggregates, "canFilter": name in [iiko.DAY_FIELD, *CARD.identity]}
        for name in CARD.groups + CARD.aggregates
    ]
    report_calls = []

    def request(opener, method, body, token=None, *, timeout):
        if method == 0:
            return {"token": "synthetic-token"}
        if method == 4:
            return [{"children": [{"type": "DEPARTMENT", "name": "Точка", "code": "К"}]}]
        report_calls.append(body)
        return {"data": [ROW]}

    monkeypatch.setattr(iiko.access, "credentials", lambda **kwargs: {})
    monkeypatch.setattr(iiko.access, "report_token", lambda auth: auth["token"])
    monkeypatch.setattr(iiko.access, "iiko_request", request)
    monkeypatch.setattr(iiko.access, "sales_report_columns", lambda *args, **kwargs: columns)
    pilot, rows = iiko.fetch_card_reference("a", "Точка", "К", DAY, opener=object())
    assert pilot == CARD and rows == iiko.parse_report(CARD, DAY, {"data": [ROW]})
    assert report_calls[0]["filters"][-2:] == [
        {"name": "Organization", "filterType": "IncludeValues", "values": ["Точка"]},
        {"name": "Organization.Code", "filterType": "IncludeValues", "values": ["К"]},
    ]
    columns.append(dict(columns[-1], name="AnotherDiscount"))
    with pytest.raises(iiko.SyncError, match="однозначно"):
        iiko.fetch_card_reference("a", "Точка", "К", DAY, opener=object())
    assert len(report_calls) == 1


def test_stored_profile_bound_to_identity_and_digest():
    raw = json.dumps(CARD.to_mapping())
    assert iiko.read_verified_card_mapping(raw, "a", "Точка", "К", CARD.digest) == CARD
    for args in [("b", "Точка", "К", CARD.digest), ("a", "Новое имя", "К", CARD.digest),
                 ("a", "Точка", "Л", CARD.digest), ("a", "Точка", "К", "x")]:
        assert iiko.read_verified_card_mapping(raw, *args) is None
    with pytest.raises(iiko.SyncError):
        iiko.sales_mappings({iiko.MAPPINGS_ENV: json.dumps([CARD.to_mapping()])})


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="isolated PostgreSQL required")
def test_full_card_reconciliation_then_import_guards(monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, tzinfo=tz)

    class Request(dict):
        app = None

        async def json(self):
            return {"day": DAY.isoformat(), "restaurant_key": "a", "by_card": True}

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            yield conn

    async def scenario():
        nonlocal conn
        conn = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        schema = "sales_card_ci_" + uuid4().hex
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text DEFAULT 'open');
                CREATE TABLE users (user_id bigint PRIMARY KEY);
                INSERT INTO restaurants(key,name) VALUES ('a','Точка');
            """)
            for file in ("002_create_sales_tables.sql", "036_sales_iiko_pilot.sql", "037_restaurant_integrations.sql",
                         "039_sales_iiko_card_profiles.sql", "040_sales_iiko_unknown_metrics.sql"):
                sql = (Path(__file__).resolve().parents[1] / "database" / file).read_text()
                await conn.execute(sql)
                await conn.execute(sql)
            await conn.execute("""
                INSERT INTO restaurant_integrations(restaurant_key,iiko_name,iiko_code) VALUES ('a','Точка','К');
                INSERT INTO sales_imports(restaurant_key,filename,file_path,status) VALUES ('a','test.xlsx','','completed');
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES (1,'a','2026-12-02',2,12.35,'Карта','{"opening_hour":13,"check_count":2,"reported_discount":1.15}');
            """)
            fake_rows = iiko.parse_report(CARD, DAY, {"data": [ROW]})
            monkeypatch.setattr(sales.db, "get_pool", lambda app: Pool())
            monkeypatch.setattr(sales, "datetime", FixedClock)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            monkeypatch.setattr(sales, "_iiko_check_running", False)
            monkeypatch.setattr(iiko, "fetch_card_reference", lambda *args: (CARD, fake_rows))
            assert await worker.card_mappings(Pool()) == ()
            response = await sales.sales_iiko_preview.__wrapped__(Request(user={"is_super_admin": False}))
            assert response.status == 403
            response = await sales.sales_iiko_preview.__wrapped__(Request(user={"is_super_admin": True}))
            assert response.status == 200 and json.loads(response.text)["matches"], response.text
            assert await worker.card_mappings(Pool()) == (CARD,)
            assert await conn.fetchval("SELECT count(*) FROM sales_records") == 1
            tomorrow = date(2026,12,3)
            def fetch_and_edit(p, day):
                asyncio.run_coroutine_threadsafe(conn.execute(
                    "UPDATE restaurant_integrations SET iiko_code='Л' WHERE restaurant_key='a'"), loop).result()
                return [dict(fake_rows[0], sale_date=tomorrow)]
            result = await worker.run_once(Pool(), CARD, tomorrow, save_records=sales._save_records,
                                          recalc_summary=sales._recalc_summary, fetch=fetch_and_edit)
            assert result == "not_verified"
            assert await worker.card_mappings(Pool()) == ()
            assert await conn.fetchval("SELECT count(*) FROM sales_records") == 1
            await conn.execute("UPDATE restaurant_integrations SET iiko_code='К' WHERE restaurant_key='a'")
            await conn.execute("UPDATE sales_iiko_schedule SET next_attempt=NOW()-INTERVAL '1 sec'")
            result = await worker.run_once(Pool(), CARD, tomorrow, save_records=sales._save_records,
                                          recalc_summary=sales._recalc_summary,
                                          fetch=lambda p,d: [dict(fake_rows[0], sale_date=tomorrow)])
            assert result == "imported"
            assert await conn.fetchval("SELECT count(*) FROM sales_records") == 2
            assert await worker.run_once(Pool(), CARD, tomorrow, save_records=sales._save_records,
                                         recalc_summary=sales._recalc_summary) == "not_due"
        finally:
            await conn.execute("SET search_path TO public")
            await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await conn.close()
    conn = None
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(scenario())
    finally:
        loop.close()


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="isolated PostgreSQL required")
def test_automatic_cards_preserve_excel_and_incomplete_provider_results(monkeypatch):
    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 4, 17, tzinfo=tz)

    async def scenario():
        schema = "sales_card_import_" + uuid4().hex
        setup = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        await setup.execute(f'CREATE SCHEMA "{schema}"')
        try:
            async with asyncpg.create_pool(
                os.environ["SALES_TEST_DSN"], min_size=1, max_size=2, server_settings={"search_path": schema},
            ) as pool:
                await pool.execute("""
                    CREATE TABLE restaurants (
                        key text PRIMARY KEY, name text NOT NULL, force_status text, territory_manager_id bigint
                    );
                    CREATE TABLE users (user_id bigint PRIMARY KEY, position text, full_name text);
                    CREATE TABLE control_guest_identity_history (user_id bigint NOT NULL);
                    INSERT INTO restaurants(key,name,force_status) VALUES ('a','Точка','open'),('b','Без карты','open'),
                        ('c','Закрытая','closed'),('office','Офис','open');
                """)
                db_dir = Path(__file__).resolve().parents[1] / "database"
                migration = (db_dir / "040_sales_iiko_unknown_metrics.sql").read_text()
                for file in ("002_create_sales_tables.sql", "004_sales_order_type_settings.sql",
                             "036_sales_iiko_pilot.sql", "037_restaurant_integrations.sql"):
                    await pool.execute((db_dir / file).read_text())
                await pool.execute(migration)
                await pool.execute("""
                    INSERT INTO restaurant_integrations(restaurant_key,iiko_name,iiko_code)
                    VALUES ('a','Точка','К'),('c','Закрытая','З'),('office','Офис','О');
                """)
                card, = await worker.configured_cards(pool)
                assert card == iiko.RestaurantCard("a", "Точка", "К")
                previous_day = DAY - timedelta(days=1)

                def row(day, amount, payment="Карта"):
                    return {"sale_date": day, "total_amount": Decimal(amount), "opening_hour": 13,
                            "payment_method": payment}

                async with pool.acquire() as conn:
                    import_id = await conn.fetchval("""
                        INSERT INTO sales_imports(restaurant_key,filename,file_path,status)
                        VALUES ('a','fixture.xlsx','','completed') RETURNING id
                    """)
                    await sales._save_records(conn, import_id, card.restaurant_key, [
                        row(previous_day, "47.20") | {"quantity": 2, "check_count": 2,
                                                     "reported_discount": 3.12, "discount_amount": 3.12},
                    ])
                    await sales._recalc_summary(conn, card.restaurant_key)

                # The two payment buckets can each include the same receipt.
                unverified = {"quantity": 1, "check_count": 1, "reported_discount": 0}
                snapshots = {previous_day: [row(previous_day, "81.20")],
                             DAY: [row(DAY, "12.35") | unverified, row(DAY, "8.05", "Наличные") | unverified]}

                monkeypatch.setattr(sales.db, "get_pool", lambda app: pool)
                monkeypatch.setattr(sales, "datetime", FixedClock)

                async def dashboard(start, end, channel="all"):
                    body = {"period": "custom", "restaurant_key": "a", "channel": channel,
                            "date_from": start.isoformat(), "date_to": end.isoformat()}
                    request = Request(body=body, admin={"is_super_admin": True})
                    response = await sales.sales_dashboard.__wrapped__(request)
                    assert response.status == 200, response.text
                    return json.loads(response.text)["data"]

                def metrics(data):
                    overview = data["overview"]
                    return overview["total_sales"], overview["checks"], overview["avg_check"], overview["discounts"]

                async def check_summaries():
                    iiko_day = await dashboard(DAY, DAY)
                    assert iiko_day["overview"]["has_iiko_revenue"] is True
                    assert metrics(iiko_day) == (20.4, None, None, None)
                    assert iiko_day["hourly_revenue"] == [{"hour": 13, "sales": 20.4, "checks": None}]
                    assert {r["method"]: (r["total_sales"], r["count"]) for r in iiko_day["by_payment"]} == {
                        "Карта": (12.35, None), "Наличные": (8.05, None),
                    }
                    summary, = iiko_day["daily_summaries"]
                    assert (summary["total_sales"], summary["transactions"], summary["avg_check"]) == (20.4, None, None)
                    records = await pool.fetch("""
                        SELECT quantity, discount_amount, extra_data
                        FROM sales_records WHERE sale_date=$1
                    """, DAY)
                    assert [(r["quantity"], r["discount_amount"], json.loads(r["extra_data"]))
                            for r in records] == [(None, None, {"opening_hour": 13})] * 2
                    excel_day = await dashboard(previous_day, previous_day)
                    assert excel_day["overview"]["has_iiko_revenue"] is False
                    assert metrics(excel_day) == (47.2, 2, 23.6, 3.12)
                    assert metrics(await dashboard(previous_day, DAY)) == (67.6, None, None, None)

                async def run(fetch=lambda card, day: snapshots):
                    return await worker.run_card_once(pool, card, DAY, save_records=sales._save_records,
                                                      recalc_summary=sales._recalc_summary, fetch=fetch)

                async def due():
                    await pool.execute("UPDATE sales_iiko_schedule SET next_attempt=NOW()-INTERVAL '1 sec'")

                def provider_error(card, day):
                    raise iiko.SyncError("Сбой тестового источника")

                assert sorted(await asyncio.gather(run(), run())) == ["imported", "not_due"]
                await check_summaries()
                await due()
                assert await run() == "unchanged"
                await due()
                assert await run(lambda card, day: {previous_day: [], DAY: []}) == "empty"
                await due()
                assert await run(provider_error) == "provider_error"
                assert await run() == "not_due"
                assert await pool.fetchval("SELECT next_attempt > NOW()+INTERVAL '25 minutes' FROM sales_iiko_schedule")
                await due()

                def temporary_503(card, day):
                    raise worker.ProbeHTTPError("test", status=503)

                assert await run(temporary_503) == "provider_error"
                assert await run() == "not_due"
                assert await pool.fetchval("""
                    SELECT next_attempt BETWEEN NOW()+INTERVAL '9 minutes' AND NOW()+INTERVAL '11 minutes'
                    FROM sales_iiko_schedule
                """)
                await due()
                await pool.execute("UPDATE restaurant_integrations SET iiko_code='Н' WHERE restaurant_key='a'")
                assert await run() == "not_due"
                rows = await pool.fetch("SELECT sale_date,sum(total_amount) FROM sales_records GROUP BY 1 ORDER BY 1")
                assert [tuple(row) for row in rows] == [(previous_day, Decimal("47.20")), (DAY, Decimal("20.40"))]
                assert await pool.fetchval("SELECT count(*) FROM sales_iiko_snapshots") == 1

                # A history batch writes only missing past dates, not either existing source.
                from utils.iiko_sales_history import history_batch
                await pool.execute("UPDATE restaurant_integrations SET iiko_code='К' WHERE restaurant_key='a'")
                lease = await worker._claim(pool, "a", None, card.identity, interval=60)
                assert lease is not None
                assert await pool.fetchval("""
                    SELECT next_attempt > NOW()+INTERVAL '100 seconds' FROM sales_iiko_schedule WHERE restaurant_key='a'
                """)
                assert await worker._claim(pool, "a", None, card.identity, interval=60) is None
                async with pool.acquire() as conn:
                    await worker._finish(conn, "a", lease, "unchanged", success=True, interval=60)
                assert await pool.fetchval("""
                    SELECT next_attempt BETWEEN NOW()+INTERVAL '55 seconds' AND NOW()+INTERVAL '65 seconds'
                    FROM sales_iiko_schedule WHERE restaurant_key='a'
                """)
                assert await worker._claim(pool, "a", None, card.identity, interval=60) is None
                await due()

                def throttled(point, day):
                    raise worker.ProbeHTTPError("test", status=429, retry_after=True, retry_after_seconds=3600)

                assert await worker.run_card_once(pool, card, DAY, save_records=sales._save_records,
                                                  recalc_summary=sales._recalc_summary, fetch=throttled,
                                                  interval=60) == "provider_error"
                assert await pool.fetchval("""
                    SELECT state='rate_limited' AND next_attempt > NOW()+INTERVAL '59 minutes'
                    FROM sales_iiko_schedule WHERE restaurant_key='a'
                """)
                assert await worker._claim(pool, "b", None, None) is None
                assert await pool.fetchval("SELECT sum(total_amount) FROM sales_records WHERE sale_date=$1", DAY) == Decimal("20.40")
                await due()

                class LimitWhileWaiting(worker._StartPacer):
                    async def wait(self):
                        await pool.execute("""
                            UPDATE sales_iiko_schedule SET state='rate_limited',next_attempt=NOW()+INTERVAL '3 minutes'
                            WHERE restaurant_key='a'
                        """)

                def must_not_call(point, day):
                    pytest.fail("A shared pause was acquired while this slot waited to start.")

                await pool.execute("""
                    INSERT INTO restaurant_integrations(restaurant_key,iiko_name,iiko_code)
                    VALUES ('b','Другая точка','Б')
                """)
                assert await worker.run_card_once(
                    pool, iiko.RestaurantCard("b", "Другая точка", "Б"), DAY,
                    save_records=sales._save_records, recalc_summary=sales._recalc_summary,
                    fetch=must_not_call, interval=60, pacer=LimitWhileWaiting(),
                ) == "rate_paused"
                await pool.execute("DELETE FROM sales_iiko_schedule WHERE restaurant_key='b'")
                await pool.execute("DELETE FROM restaurant_integrations WHERE restaurant_key='b'")
                await due()
                older_day = previous_day - timedelta(days=1)

                def history_report(card, start, end):
                    return {d: [row(d, "999.99")] for d in (older_day, previous_day, DAY)}

                async def backfill(apply):
                    return await history_batch(pool, card, older_day, DAY, apply=apply, fetch=history_report,
                                               save_records=sales._save_records,
                                               recalc_summary=sales._recalc_summary, clock=FixedClock)

                assert list((await backfill(False)).values()) == ["available", "existing", "existing"]
                assert await pool.fetchval("SELECT count(*) FROM sales_iiko_snapshots") == 1
                assert list((await backfill(True)).values()) == ["imported", "existing", "existing"]
                assert list((await backfill(True)).values()) == ["existing", "existing", "existing"]
                assert metrics(await dashboard(older_day, older_day)) == (999.99, None, None, None)
                await check_summaries()

                async def old_summary_row_versions():
                    return [tuple(r) for r in await pool.fetch("""
                        SELECT summary_date,total_sales,xmin::text FROM sales_daily_summary
                        WHERE restaurant_key='a' AND summary_date < $1 ORDER BY summary_date
                    """, DAY)]

                historical = await old_summary_row_versions()
                assert [r[:2] for r in historical] == [(older_day, Decimal("999.99")),
                                                       (previous_day, Decimal("47.20"))]

                # One receipt was split into both payment buckets. Only the independent
                # hourly iiko aggregate contributes a count to all-channel analytics.
                with_metrics = {**snapshots, DAY: [
                    snapshots[DAY][0] | {"iiko_hour_checks_contribution": 1, "iiko_hour_discount_contribution": "3.50"},
                    snapshots[DAY][1] | {"iiko_hour_checks_contribution": 0, "iiko_hour_discount_contribution": "0"},
                ]}
                await due()
                assert await run(lambda card, day: with_metrics) == "imported"
                assert await old_summary_row_versions() == historical
                data = await dashboard(DAY, DAY)
                assert metrics(data) == (20.4, 1, 20.4, 3.5)
                assert data["hourly_revenue"][0]["checks"] == 1
                assert data["turnover_chart"]["points"][13]["checks"] == 1
                assert data["executive_restaurants"][0]["current"]["checks"] == 1
                await pool.execute("""INSERT INTO sales_order_type_settings(id,mapping)
                    VALUES (1,'{"Карта":"Зал","Наличные":"Зал"}')""")
                assert (await dashboard(DAY, DAY))["executive_restaurants"][0]["current"]["hall_checks"] is None
                assert metrics(await dashboard(DAY, DAY, "hall")) == (20.4, None, None, None)
                assert metrics(await dashboard(previous_day, DAY)) == (67.6, 3, 67.6 / 3, 6.62)
                await due()
                assert await run() == "unchanged"  # optional metrics outage cannot erase known totals
                assert metrics(await dashboard(DAY, DAY)) == (20.4, 1, 20.4, 3.5)
                await due()
                changed_revenue = {**snapshots, DAY: [row(DAY,"22.00")]}
                assert await run(lambda card, day: changed_revenue) == "imported"
                assert metrics(await dashboard(DAY, DAY)) == (22.0, None, None, None)
                assert metrics(await dashboard(previous_day, previous_day)) == (47.2, 2, 23.6, 3.12)


        finally:
            await setup.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await setup.close()

    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="isolated PostgreSQL required")
def test_unknown_metrics_migration_preserves_existing_iiko_and_excel_reports():
    async def scenario():
        schema = "sales_iiko_history_" + uuid4().hex
        conn = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY);
                CREATE TABLE users (user_id bigint PRIMARY KEY);
                INSERT INTO restaurants VALUES ('a');
            """)
            db_dir = Path(__file__).resolve().parents[1] / "database"
            for name in ("002_create_sales_tables.sql", "036_sales_iiko_pilot.sql"):
                await conn.execute((db_dir / name).read_text())

            imports = await conn.fetch("""
                INSERT INTO sales_imports(restaurant_key,filename,file_path,status,rows_count)
                VALUES ('a','Автоимпорт iikoCloud','','completed',1),
                       ('a','archive.xlsx','archive.xlsx','completed',1)
                RETURNING id, filename
            """)
            ids = {row["filename"]: row["id"] for row in imports}
            iiko_import = ids["Автоимпорт iikoCloud"]
            await conn.execute("""
                INSERT INTO sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint)
                VALUES ('a',$1,$2,'archived')
            """, DAY, iiko_import)
            await sales._save_records(conn, iiko_import, "a", [
                {"sale_date": DAY, "payment_method": "Карта", "opening_hour": 13,
                 "total_amount": Decimal("120.30"), "quantity": 3, "check_count": 3,
                 "discount_amount": Decimal("7.50"), "reported_discount": 7.50},
            ])
            await sales._save_records(conn, ids["archive.xlsx"], "a", [
                {"sale_date": DAY - timedelta(days=1), "payment_method": "Наличные", "opening_hour": 13,
                 "total_amount": Decimal("47.20"), "quantity": 2, "check_count": 2,
                 "discount_amount": Decimal("3.12"), "reported_discount": 3.12},
            ])
            await sales._recalc_summary(conn, "a")

            async def history():
                return (
                    await conn.fetch("SELECT * FROM sales_imports ORDER BY id"),
                    await conn.fetch("SELECT * FROM sales_records ORDER BY id"),
                    await conn.fetch("SELECT * FROM sales_daily_summary ORDER BY id"),
                    await conn.fetch("SELECT * FROM sales_iiko_snapshots ORDER BY sale_date"),
                )

            before = await history()
            migration = (db_dir / "040_sales_iiko_unknown_metrics.sql").read_text()
            await conn.execute(migration)
            assert await history() == before
            await conn.execute(migration)
            assert await history() == before
        finally:
            await conn.execute("SET search_path TO public")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())


def test_emergency_sync_requires_superadmin_and_accepts_today_not_future(monkeypatch):
    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    calls = []

    async def mocked(pool, keys, day, **opts):
        calls.append((keys, day, opts["live"]))
        return {"rows": [], "version": None, "applied": False}

    monkeypatch.setattr(sales.iiko_sales_resync, "resync", mocked)
    monkeypatch.setattr(sales.db, "get_pool", lambda _app: None)

    async def scenario():
        handler = sales.sales_iiko_emergency_sync.__wrapped__
        body = {"action": "preview", "day": DAY.isoformat(), "restaurant_keys": ["a", "b"]}
        assert (await handler(Request(user={"is_super_admin": False}, body=body))).status == 403
        for changes in ({"action": "apply"}, {"restaurant_keys": ["a", "a"]},
                        {"restaurant_keys": ["a", "b", "c"]}, {"day": "2099-12-01"},
                        {"action": "apply", "version": "!" * 64}):
            assert (await handler(Request(user={"is_super_admin": True}, body=body | changes))).status == 400
        admin = {"is_super_admin": True, "user_id": 42}
        today = datetime.now(worker.CLOCK).date()
        assert (await handler(Request(user=admin, body=body | {"day":today.isoformat()}))).status == 200
        assert calls == [(["a", "b"], today, True)]
    asyncio.run(scenario())


def test_iiko_pause_status_is_read_only_and_superadmin_only(monkeypatch):
    class Request(dict):
        app = None

    calls = []
    until = datetime(2026, 12, 6, 11, 38, 42, tzinfo=worker.CLOCK)

    class Pool:
        @asynccontextmanager
        async def acquire(self):
            calls.append("read")
            yield object()

    async def active(conn):
        return until

    monkeypatch.setattr(sales.db, "get_pool", lambda _app: Pool())
    monkeypatch.setattr(sales.iiko_sales_resync, "active_pause_until", active)

    async def scenario():
        handler = sales.sales_iiko_pause_status.__wrapped__
        assert (await handler(Request(user={"is_super_admin": False}))).status == 403
        assert calls == []
        result = await handler(Request(user={"is_super_admin": True}))
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text) == {"paused_until": "2026-12-06T11:38:42+03:00"}
        assert calls == ["read"]

    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="isolated PostgreSQL required")
def test_emergency_sync_replaces_both_points_or_neither_and_archives_file_rows(monkeypatch):
    from utils import iiko_sales_resync as repair

    class FixedClock:
        @staticmethod
        def now(tz):
            return datetime.combine(DAY, datetime.min.time(), tzinfo=tz)

    monkeypatch.setattr(repair, "datetime", FixedClock)

    async def scenario():
        schema = "sales_repair_" + uuid4().hex
        setup = await asyncpg.connect(os.environ["SALES_TEST_DSN"])
        await setup.execute(f'CREATE SCHEMA "{schema}"')
        try:
            async with asyncpg.create_pool(
                os.environ["SALES_TEST_DSN"], min_size=1, max_size=2, server_settings={"search_path": schema},
            ) as pool:
                await pool.execute("""
                    CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text);
                    CREATE TABLE users (user_id bigint PRIMARY KEY);
                    INSERT INTO restaurants VALUES ('a','Цветной','open'),('b','Щёлковская','open'),('c','ЦДМ','open');
                """)
                db_dir = Path(__file__).resolve().parents[1] / "database"
                for file in ("002_create_sales_tables.sql", "036_sales_iiko_pilot.sql",
                             "037_restaurant_integrations.sql", "040_sales_iiko_unknown_metrics.sql",
                             "042_sales_iiko_replaced_records.sql"):
                    await pool.execute((db_dir / file).read_text())
                await pool.execute("""
                    INSERT INTO restaurant_integrations(restaurant_key,iiko_name,iiko_code)
                    VALUES ('a','Цветной','ЦВ'),('b','Щёлковская','ЩЛ'),('c','ЦДМ','ЦДМ')
                """)

                def row(day, amount):
                    return {"sale_date": day, "total_amount": Decimal(amount), "opening_hour": 13,
                            "payment_method": "Карта"}

                earlier = DAY - timedelta(days=1)
                async with pool.acquire() as conn, conn.transaction():
                    for key, day, amount in [("a", DAY, "100"), ("b", DAY, "100"), ("c", DAY, "55"), ("a", earlier, "22")]:
                        await worker._store_snapshot(conn, key, day, [row(day, amount)], sales._save_records)

                expected = {"a": [row(DAY, "80.25")], "b": [row(DAY, "100.00")]}

                def fetch(card, first, last, **kwargs):
                    assert first == last == DAY
                    return {DAY: expected[card.restaurant_key]}

                async def run(version=None, recalc=sales._recalc_summary, live=False):
                    return await repair.resync(pool, ["b", "a"], DAY, actor_id=42, version=version,
                                               save_records=sales._save_records, recalc_summary=recalc, fetch=fetch, live=live)

                async def totals():
                    return [tuple(r) for r in await pool.fetch("""
                        SELECT restaurant_key,sale_date,total_amount FROM sales_records ORDER BY 1,2
                    """)]

                initial = await totals()
                preview = await run()
                assert [r["after"] for r in preview["rows"]] == ["80.25", "100.00"]
                assert await totals() == initial
                saved = expected["b"]
                expected["b"] = []
                assert (await run())["version"] is None
                with pytest.raises(repair.ResyncConflict):
                    await run(preview["version"])
                assert await totals() == initial
                expected["b"] = saved

                async def failed_calculation(conn, key):
                    raise RuntimeError("synthetic commit failure")

                with pytest.raises(RuntimeError, match="synthetic"):
                    await run(preview["version"], recalc=failed_calculation)
                assert await totals() == initial
                assert (await run(preview["version"]))["applied"]
                assert await totals() == [("a", earlier, Decimal("22.00")), ("a", DAY, Decimal("80.25")),
                                          ("b", DAY, Decimal("100.00")), ("c", DAY, Decimal("55.00"))]
                with pytest.raises(repair.ResyncConflict):
                    await run(preview["version"])
                fresh = await run()
                check = await run(fresh["version"])
                assert [r["status"] for r in check["rows"]] == ["unchanged", "unchanged"]

                async with pool.acquire() as conn, conn.transaction():
                    xlsx = await conn.fetchval("""
                        INSERT INTO sales_imports(restaurant_key, filename, file_path, status)
                        VALUES ('b','restore.xlsx','','completed') RETURNING id
                    """)
                    await conn.execute("DELETE FROM sales_records WHERE restaurant_key='b' AND sale_date=$1", DAY)
                    await sales._save_records(conn, xlsx, "b", [row(DAY, "123.30") | {"quantity": 2}])
                before_excel = await totals()
                protected = await run()
                assert protected["rows"][1]["status"] == "replace_file" and protected["version"]
                with pytest.raises(repair.ResyncConflict):
                    await run(fresh["version"])
                assert await totals() == before_excel
                assert not await pool.fetchval("SELECT count(*) FROM sales_iiko_replaced_records")
                assert (await run(protected["version"]))["applied"]
                assert await totals() == [("a", earlier, Decimal("22.00")), ("a", DAY, Decimal("80.25")),
                                          ("b", DAY, Decimal("100.00")), ("c", DAY, Decimal("55.00"))]
                archive = await pool.fetchrow("""
                    SELECT restaurant_key,sale_date,replaced_by,original_row->>'total_amount' AS total
                    FROM sales_iiko_replaced_records
                """)
                assert tuple(archive) == ("b", DAY, 42, "123.30")

                now = await pool.fetchval("SELECT NOW()")
                for key, state, offset in (("a","rate_limited",20), ("b","rate_limited",35), ("c","running",60)):
                    await pool.execute("""
                        INSERT INTO sales_iiko_schedule(restaurant_key,next_attempt,attempt_id,state,updated_at)
                        VALUES($1,$2,$3,$4,$5)
                    """, key, now+timedelta(minutes=offset), uuid4(), state, now)
                with pytest.raises(repair.ResyncPaused) as blocked_pause:
                    await run(live=True)
                assert blocked_pause.value.until == now + timedelta(minutes=35)
                assert blocked_pause.value.until.astimezone(worker.CLOCK).strftime("%H:%M:%S") in str(blocked_pause.value)
                assert "МСК" in str(blocked_pause.value)
                await pool.execute("UPDATE sales_iiko_schedule SET next_attempt=NOW()-INTERVAL '1 second'")
                async with pool.acquire() as conn:
                    assert await repair.active_pause_until(conn) is None

                expected["a"] = [row(DAY, "80.24")]
                blocked = await run(live=True)
                assert blocked["rows"][0]["status"] == "live_regression" and blocked["version"] is None
                expected["a"] = [row(DAY, "90.25") | {"opening_hour":14}]
                blocked = await run(live=True)
                assert blocked["rows"][0]["status"] == "live_incomplete" and blocked["version"] is None
                expected["a"] = [row(DAY, "90.25")]
                live_preview = await run(live=True)
                assert live_preview["version"] and live_preview["rows"][0]["after"] == "90.25"
                expected["a"] = [row(DAY, "95.25")]
                applied = await run(live_preview["version"], live=True)
                assert applied["applied"] and applied["rows"][0]["after"] == "95.25"
                assert await totals() == [("a", earlier, Decimal("22.00")), ("a", DAY, Decimal("95.25")),
                                          ("b", DAY, Decimal("100.00")), ("c", DAY, Decimal("55.00"))]
                # A concurrent scheduled write invalidates the operator's preview.
                next_preview = await run(live=True)
                async with pool.acquire() as conn, conn.transaction():
                    await worker._store_snapshot(conn, "a", DAY, [row(DAY, "97")], sales._save_records)
                expected["a"] = [row(DAY, "101.25")]
                with pytest.raises(repair.ResyncConflict):
                    await run(next_preview["version"], live=True)
                assert await pool.fetchval("SELECT total_amount FROM sales_records WHERE restaurant_key='a' AND sale_date=$1", DAY) == Decimal("97.00")

        finally:
            await setup.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await setup.close()
    asyncio.run(scenario())


def test_sales_file_entrypoints_isolate_legacy_history():
    paths = {route.path: route.handler for route in sales.routes}
    assert paths["/api/sales/upload"] is paths["/api/sales/imports/delete"]
    result = asyncio.run(paths["/api/sales/upload"].__wrapped__(None))
    assert result.status == 410


@pytest.mark.skipif(not os.getenv("SALES_TEST_DSN"), reason="isolated PostgreSQL required")
def test_confirmed_empty_card_day_is_a_zero_fact_not_a_transaction(monkeypatch):
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Moscow")
    stamp = datetime(2026, 12, 4, 17, tzinfo=tz)
    day = stamp.date() - timedelta(days=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return stamp.astimezone(tz) if tz else stamp.replace(tzinfo=None)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    async def scenario():
        dsn = os.environ["SALES_TEST_DSN"]
        schema = "sales_zero_day_" + uuid4().hex
        setup = await asyncpg.connect(dsn)
        try:
            await setup.execute(f'CREATE SCHEMA "{schema}"')
            async with asyncpg.create_pool(dsn, min_size=1, max_size=2,
                                           server_settings={"search_path": schema}) as pool:
                await pool.execute("""
                    CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL,
                        force_status text, territory_manager_id bigint, sort integer);
                    CREATE TABLE users (user_id bigint PRIMARY KEY, position text, full_name text);
                    CREATE TABLE control_guest_identity_history (user_id bigint NOT NULL, full_name text, login text);
                    INSERT INTO users VALUES (1,'Admin','Test');
                    INSERT INTO restaurants(key,name,force_status)
                    VALUES ('empty','Zero','open'),('missing','Unknown','open'),('other','Positive','open');
                """)
                db_dir = Path(__file__).resolve().parents[1] / "database"
                for file in ("002_create_sales_tables.sql", "004_sales_order_type_settings.sql",
                             "023_sales_daily_plans.sql", "036_sales_iiko_pilot.sql", "037_restaurant_integrations.sql",
                             "040_sales_iiko_unknown_metrics.sql", "041_sales_hall_plans.sql",
                             "049_sales_plan_hall_methods.sql"):
                    await pool.execute((db_dir / file).read_text())
                await pool.execute("""
                    INSERT INTO restaurant_integrations(restaurant_key,iiko_name,iiko_code)
                    VALUES ('empty','Zero','З'),('missing','Unknown','Н'),('other','Positive','П');
                    INSERT INTO sales_order_type_settings (id,mapping,hall_methods)
                    VALUES (1,'{"Cash":"Зал"}','["Cash"]');
                """)
                await pool.execute("""
                    INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
                    SELECT r.key,$1,100,1 FROM restaurants r;
                """, day)
                await pool.execute("""
                    INSERT INTO sales_hall_daily_plans(restaurant_key,plan_date,amount,updated_by)
                    SELECT r.key,$1,100,1 FROM restaurants r;
                """, day)
                monkeypatch.setattr(sales.db, "get_pool", lambda app: pool)
                monkeypatch.setattr(sales, "datetime", Clock)
                monkeypatch.setattr(worker, "datetime", Clock)
                cards = {card.restaurant_key: card for card in await worker.configured_cards(pool)}

                def valid(day, amount):
                    return [{"opening_hour": 13, "payment_method": "Cash", "total_amount": Decimal(amount)}]

                async def run(key, source):
                    return await worker.run_card_once(pool, cards[key], stamp.date(),
                        save_records=sales._save_records, recalc_summary=sales._recalc_summary, fetch=source)

                async def request(handler, **extra):
                    rsp = await handler.__wrapped__(Request(admin={"user_id":1,"is_super_admin":True},
                        body={"date_from":str(day),"date_to":str(day),**extra}))
                    assert rsp.status == 200, rsp.text
                    return json.loads(rsp.text)

                def outage(card, day):
                    raise worker.ProbeHTTPError("test", status=503)

                assert await run("missing", outage) == "provider_error"
                from utils.sales_hourly_plan import reference_dates
                async with pool.acquire() as conn:
                    for ref in reference_dates(stamp.date())[:2]:
                        await worker._store_snapshot(conn,"empty",ref,valid(ref,"20"),sales._save_records,
                            observed_at=datetime.combine(ref+timedelta(days=1), stamp.timetz()))
                for table in ("sales_daily_plans", "sales_hall_daily_plans"):
                    await pool.execute(f"""
                        INSERT INTO {table}(restaurant_key,plan_date,amount,updated_by)
                        VALUES ('empty',$1,100,1);
                    """, stamp.date())
                assert await run("empty", lambda *_: {day:[], stamp.date():[]}) == "imported"
                assert await run("other", lambda *_: {day:valid(day,"140")}) == "imported"
                for channel in ("all", "hall"):
                    plan = (await request(sales.sales_plans,channel=channel))["data"]["restaurants"]
                    rows = {r["key"]:r for r in plan}
                    assert (rows["empty"]["plan"], rows["empty"]["actual"], rows["empty"]["actual_days"]) == (100,0,1)
                    assert (rows["missing"]["actual"], rows["missing"]["actual_days"]) == (None,0)
                    paired = [r for r in plan if r["actual_days"] == 1]
                    assert sum(r["actual"] for r in paired) == 140
                    assert sum(r["plan"] for r in paired) == 200
                    today = (await request(sales.sales_plans,channel=channel,
                        date_from=str(stamp.date()),date_to=str(stamp.date())))["data"]["restaurants"]
                    pace = next(r["pace"] for r in today if r["key"]=="empty")
                    assert pace["actual"] == 0 and pace["plan_to_now"] == 100
                    assert pace["as_of"] == "17:00" and pace["history_days"] == 2
                turnover = {r["key"]:r["turnover"] for r in
                            (await request(sales.sales_restaurant_turnover))["data"]}
                assert turnover["empty"]["total"] == 0 and turnover["missing"] is None
                assert (await request(sales.sales_records,restaurant_key="empty"))["data"]["records"] == []
                await pool.execute("UPDATE sales_iiko_schedule SET next_attempt=NOW()-INTERVAL '1 sec'")
                assert await run("empty", lambda *_: {day:[]}) == "unchanged"
                await pool.execute("UPDATE sales_iiko_schedule SET next_attempt=NOW()-INTERVAL '1 sec'")
                assert await run("empty", lambda *_: {day:valid(day,"20")}) == "imported"
                await pool.execute("UPDATE sales_iiko_schedule SET next_attempt=NOW()-INTERVAL '1 sec'")
                assert await run("empty", lambda *_: {day:[]}) == "empty"
                assert await pool.fetchval("SELECT SUM(total_amount) FROM sales_records WHERE restaurant_key='empty' AND sale_date=$1", day) == 20
        finally:
            await setup.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await setup.close()

    asyncio.run(scenario())
