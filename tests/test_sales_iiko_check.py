import asyncio
import json
from unittest.mock import AsyncMock, Mock

from routes import sales


def test_superadmin_runs_only_configured_manual_check(monkeypatch):
    values = {"appId": "fixture-app", "clientSecret": "fixture-private", "apiKey": "fixture-key"}
    read_credentials = Mock(return_value=values)
    check_access = Mock(return_value=(1, 21))
    verify_session = AsyncMock(side_effect=[
        None, {"is_super_admin": False}, {"is_super_admin": True}, {"is_super_admin": True},
    ])
    monkeypatch.setattr(sales, "_sales_user", verify_session)
    monkeypatch.setattr(sales.iiko_probe, "credentials", read_credentials)
    monkeypatch.setattr(sales.iiko_probe, "check_access", check_access)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)

    async def run():
        for _ in range(2):
            assert (await sales.sales_iiko_check({})).status == 403
        read_credentials.assert_not_called()
        result = await sales.sales_iiko_check({})
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text) == {"success": True, "organizations": 1, "fields": 21}
        assert (await sales.sales_iiko_check({})).status == 429

    asyncio.run(run())
    read_credentials.assert_called_once_with(interactive=False)
    check_access.assert_called_once_with(values, timeout=15)


def test_missing_secrets_prevent_network_calls(monkeypatch):
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(return_value={"is_super_admin": True}))
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    monkeypatch.setattr(sales.iiko_probe, "credentials", Mock(side_effect=sales.iiko_probe.ProbeError("fixture")))
    check_access = Mock()
    monkeypatch.setattr(sales.iiko_probe, "check_access", check_access)
    result = asyncio.run(sales.sales_iiko_check({}))
    assert result.status == 503
    check_access.assert_not_called()


def test_source_preview_requires_superadmin_and_closed_day(monkeypatch):
    from datetime import date, datetime
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, tzinfo=tz)

    class Request(dict):
        async def json(self):
            return self["body"]

    mock = Mock(return_value=("fixture-id", "81941.00"))
    monkeypatch.setattr(sales, "datetime", Clock)
    monkeypatch.setattr(sales.iiko_sales, "preview_daily_revenue", mock)
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(side_effect=[
        {"is_super_admin": False}, {"is_super_admin": True}, {"is_super_admin": True}, {"is_super_admin": True},
    ]))
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)

    async def run():
        req = Request(body={"day": "2026-12-03", "name": "Беляево", "code": "БЛ"})
        assert (await sales.sales_iiko_source_preview(req)).status == 403
        assert (await sales.sales_iiko_source_preview(req)).status == 400
        mock.assert_not_called()
        req["body"]["day"] = "2026-12-02"
        result = await sales.sales_iiko_source_preview(req)
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text)["revenue"] == "81941.00"
        assert (await sales.sales_iiko_source_preview(req)).status == 429

    asyncio.run(run())
    mock.assert_called_once_with("Беляево", "БЛ", date(2026, 12, 2))


def test_saved_olap_requires_superadmin_and_reuses_manual_rate_limit(monkeypatch):
    values = {"apiKey": "fixture"}
    read = Mock(return_value=values)
    listing = Mock(return_value=(1, ["Беляево"]))
    verify_session = AsyncMock(side_effect=[
        None, {"is_super_admin": False}, {"is_super_admin": True}, {"is_super_admin": True},
    ])
    monkeypatch.setattr(sales, "_sales_user", verify_session)
    monkeypatch.setattr(sales.iiko_probe, "credentials", read)
    monkeypatch.setattr(sales.iiko_probe, "check_saved_olap", listing)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)

    async def run():
        for _ in range(2):
            assert (await sales.sales_iiko_saved_olap({})).status == 403
        read.assert_not_called()
        result = await sales.sales_iiko_saved_olap({})
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text) == {"success": True, "count": 1, "names": ["Беляево"]}
        blocked = await sales.sales_iiko_check({})
        assert blocked.status == 429 and blocked.headers["Retry-After"] == "60"
        listing.assert_called_once_with(values)

    asyncio.run(run())


def test_direct_payment_preview_is_opt_in(monkeypatch):
    from datetime import date, datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, tzinfo=tz)

    class Request(dict):
        async def json(self):
            return self["body"]

    rows = [{"hour": 9, "payment_method": "Карта", "revenue": "81941"}]
    mocked = Mock(return_value=sales.iiko_sales.RevenuePreview(None, "81941", rows))
    monkeypatch.setattr(sales, "datetime", Clock)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(return_value={"is_super_admin": True}))
    monkeypatch.setattr(sales.iiko_sales, "preview_payment_revenue", mocked)

    async def run():
        req = Request(body={"day": "2026-12-02", "name": "Беляево", "code": "БЛ", "breakdown": "true"})
        assert (await sales.sales_iiko_source_preview(req)).status == 400
        mocked.assert_not_called()
        req["body"]["breakdown"] = True
        result = await sales.sales_iiko_source_preview(req)
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text)["rows"] == rows

    asyncio.run(run())
    mocked.assert_called_once_with("Беляево", "БЛ", date(2026, 12, 2))


def test_network_preview_does_not_guess_a_restaurant(monkeypatch):
    from datetime import datetime
    from types import SimpleNamespace

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, tzinfo=tz)

    class Request(dict):
        async def json(self):
            return self["body"]

    read_db = Mock()
    monkeypatch.setattr(sales, "datetime", Clock)
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(return_value={"is_super_admin": True}))
    monkeypatch.setattr(sales.db, "get_pool", read_db)
    monkeypatch.setattr(sales.iiko_sales, "sales_mappings", lambda _: (
        SimpleNamespace(restaurant_key="belyaevo"), SimpleNamespace(restaurant_key="other"),
    ))
    for selection in ({}, {"restaurant_key": "unmapped"}, {"restaurant_key": ["other"]}):
        req = Request(body={"day": "2026-12-02", **selection})
        assert asyncio.run(sales.sales_iiko_preview(req)).status == 400
    read_db.assert_not_called()


def test_saved_card_preview_uses_server_values_and_compares_read_only(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date, datetime
    from decimal import Decimal

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, tzinfo=tz)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    read_card = AsyncMock(side_effect=[None, {"name": "Беляево", "iiko_name": "Беляево iiko", "iiko_code": "БЛ"}])
    read_excel = AsyncMock(return_value=[{"payment_method": "Карта", "total_amount": Decimal("81.40"),
                                          "extra_data": {"opening_hour": 10}}])
    conn = Mock(fetchrow=read_card, fetch=read_excel)

    @asynccontextmanager
    async def acquire():
        yield conn

    pg_pool = Mock(return_value=Mock(acquire=acquire))
    monkeypatch.setattr(sales.db, "get_pool", pg_pool)
    monkeypatch.setattr(sales, "datetime", Clock)
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(return_value={"is_super_admin": True}))
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    rows = [{"hour": 10, "payment_method": "Карта", "revenue": "81.40"}]
    fetch = Mock(return_value=sales.iiko_sales.RevenuePreview(None, "81.40", rows))
    monkeypatch.setattr(sales.iiko_sales, "preview_payment_revenue", fetch)

    def call(**fields):
        return sales.sales_iiko_source_preview(Request(body={"day": "2026-12-02", "breakdown": True, **fields}))

    async def run():
        assert (await call(restaurant_key="belyaevo", name="Чужой", code="XX")).status == 400
        pg_pool.assert_not_called()
        assert (await call(restaurant_key="closed")).status == 409
        fetch.assert_not_called()
        result = await call(restaurant_key="belyaevo")
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text)["restaurant_name"] == "Беляево"
        assert json.loads(result.text)["excel_comparison"] == {
            "status": "matched", "excel_revenue": "81.40", "different_groups": 0,
        }
        fetch.assert_called_once_with("Беляево iiko", "БЛ", date(2026, 12, 2))
        read_excel.assert_awaited_once_with(sales._IIKO_EXCEL_REFERENCE, "belyaevo", date(2026, 12, 2))
        conn.execute.assert_not_called()
        assert (await call(restaurant_key="belyaevo")).status == 429
        assert read_card.await_count == 2

    asyncio.run(run())


def test_configured_restaurants_denies_non_superadmin_and_hides_internal_fields(monkeypatch):
    from contextlib import asynccontextmanager

    class Request(dict):
        app = None

    fetch = AsyncMock(return_value=[{"key": "a", "name": "Беляево", "iiko_name": "Внутреннее имя",
                                     "iiko_code": "БЛ", "restaurant_email": "branch@example.test"}])

    @asynccontextmanager
    async def acquire():
        yield Mock(fetch=fetch)

    monkeypatch.setattr(sales.db, "get_pool", lambda _: Mock(acquire=acquire))
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(side_effect=[
        {"is_super_admin": False}, {"is_super_admin": True},
    ]))

    async def run():
        assert (await sales.sales_iiko_configured_restaurants(Request())).status == 403
        fetch.assert_not_called()
        result = await sales.sales_iiko_configured_restaurants(Request())
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text) == {"restaurants": [{"key": "a", "name": "Беляево"}]}

    asyncio.run(run())


def test_transport_diagnostic_requires_superadmin_and_shares_cooldown_without_secrets(monkeypatch):
    auth = AsyncMock(side_effect=[None, {"is_super_admin": False}, {"is_super_admin": True}, {"is_super_admin": True}])
    compare = Mock(return_value={"mode": "shared_proxy", "standard": {"result": "http"}, "sales": None})
    credentials = Mock(side_effect=AssertionError("not allowed to read credentials"))
    monkeypatch.setattr(sales, "_sales_user", auth)
    monkeypatch.setattr(sales.iiko_probe, "compare_transports", compare)
    monkeypatch.setattr(sales.iiko_probe, "credentials", credentials)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)

    async def run():
        for _ in range(2):
            assert (await sales.sales_iiko_transport_check({})).status == 403
        compare.assert_not_called()
        response = await sales.sales_iiko_transport_check({})
        assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
        assert json.loads(response.text) == {"success": True, **compare.return_value}
        second = await sales.sales_iiko_check({})
        assert second.status == 429 and second.headers["Retry-After"] == "60"
    asyncio.run(run())
    credentials.assert_not_called()
    compare.assert_called_once_with()


def test_receipt_metric_preview_is_superadmin_card_only_and_does_not_write(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date, datetime
    from decimal import Decimal

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 10, tzinfo=tz)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    read_card = AsyncMock(return_value={"name": "Беляево", "iiko_name": "Беляево iiko", "iiko_code": "БЛ"})
    read_excel = AsyncMock(return_value=[
        {"payment_method": "Карта", "total_amount": Decimal("20.40"),
         "extra_data": {"opening_hour": 10, "check_count": 1, "reported_discount": Decimal("1.00")}},
        {"payment_method": "Наличные", "total_amount": Decimal("21.00"),
         "extra_data": {"opening_hour": 10, "check_count": 1, "reported_discount": Decimal("2.50")}},
    ])
    conn = Mock(fetchrow=read_card, fetch=read_excel)

    @asynccontextmanager
    async def acquire():
        yield conn

    pg_pool = Mock(return_value=Mock(acquire=acquire))
    monkeypatch.setattr(sales.db, "get_pool", pg_pool)
    monkeypatch.setattr(sales, "datetime", Clock)
    access = AsyncMock(return_value={"is_super_admin": False})
    monkeypatch.setattr(sales, "_sales_user", access)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    fetch = Mock(return_value={"revenue": "41.40", "checks": 1, "discount": "3.50", "fields": {}})
    monkeypatch.setattr(sales.iiko_sales, "preview_receipt_metrics", fetch)

    def call(**fields):
        return sales.sales_iiko_source_preview(Request(body={"day": "2026-12-02", "receipt_metrics": True, **fields}))

    async def run():
        assert (await call(restaurant_key="belyaevo")).status == 403
        access.return_value = {"is_super_admin": True}
        assert (await call(name="Беляево", code="БЛ")).status == 400
        assert (await call(restaurant_key="belyaevo", breakdown=True)).status == 400
        pg_pool.assert_not_called()
        result = await call(restaurant_key="belyaevo")
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text)["receipt_metrics"]["checks"] == 1
        assert json.loads(result.text)["excel_reference"] == {"revenue": "41.40", "checks": 2, "discount": "3.50"}
        fetch.assert_called_once_with("Беляево iiko", "БЛ", date(2026, 12, 2))
        conn.execute.assert_not_called()

    asyncio.run(run())


def test_receipt_import_diagnostic_reads_today_without_writes(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date, datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 4, 22, tzinfo=tz)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    conn = Mock(fetchrow=AsyncMock(return_value={"name":"Беляево","iiko_name":"Беляево","iiko_code":"БЛ"}))

    @asynccontextmanager
    async def acquire():
        yield conn

    pg_pool = Mock(return_value=Mock(acquire=acquire))
    monkeypatch.setattr(sales.db, "get_pool", pg_pool)
    monkeypatch.setattr(sales, "datetime", Clock)
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(return_value={"is_super_admin":True}))
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    diagnose = Mock(return_value={"enabled": True,"result":"different"})
    monkeypatch.setattr(sales.iiko_sales, "preview_receipt_import", diagnose)

    def call(day):
        return sales.sales_iiko_source_preview(Request(body={
            "day":day,"receipt_import":True,"restaurant_key":"a"}))

    async def run():
        assert (await call("2026-12-03")).status == 400
        pg_pool.assert_not_called()
        result = await call("2026-12-04")
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text)["receipt_import"]["result"] == "different"
        diagnose.assert_called_once_with("Беляево","БЛ",date(2026,12,4))
        conn.execute.assert_not_called()
        conn.fetch.assert_not_called()

    asyncio.run(run())


def test_channel_checks_diagnostic_is_superadmin_only_and_reads_one_closed_day(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date, datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 12, 10, tzinfo=tz)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    conn = Mock(fetchrow=AsyncMock(return_value={
        "name": "Беляево", "iiko_name": "Беляево", "iiko_code": "БЛ",
    }))

    @asynccontextmanager
    async def acquire():
        yield conn

    pg_pool = Mock(return_value=Mock(acquire=acquire))
    monkeypatch.setattr(sales.db, "get_pool", pg_pool)
    monkeypatch.setattr(sales, "datetime", Clock)
    identity = AsyncMock(return_value={"is_super_admin": False})
    monkeypatch.setattr(sales, "_sales_user", identity)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    diagnose = Mock(return_value={"channel_checks": "matched", "verified_checks": 3})
    monkeypatch.setattr(sales.iiko_sales, "preview_channel_checks", diagnose)

    def call(**fields):
        request = Request(body={
            "day": "2026-12-11", "receipt_channel_checks": True, "restaurant_key": "a",
        } | fields)
        return sales.sales_iiko_source_preview(request)

    async def run():
        assert (await call()).status == 403
        identity.return_value = {"is_super_admin": True}
        for fields in ({"day": "2026-12-12"}, {"day": "2026-11-10"},
                       {"restaurant_key": None}, {"restaurant_key": ["a", "b"]},
                       {"breakdown": True}, {"receipt_channel_checks": 1}):
            assert (await call(**fields)).status == 400
        pg_pool.assert_not_called()
        diagnose.assert_not_called()
        result = await call()
        assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
        assert json.loads(result.text) == {
            "restaurant_name": "Беляево", "success": True, "day": "2026-12-11",
            "receipt_channel_checks": {"channel_checks": "matched", "verified_checks": 3},
        }
        diagnose.assert_called_once_with("Беляево", "БЛ", date(2026, 12, 11))
        conn.fetchrow.assert_awaited_once()
        conn.execute.assert_not_called()
        conn.fetch.assert_not_called()
        assert (await call()).status == 429
        diagnose.assert_called_once()

    asyncio.run(run())


def test_catalogue_check_uses_sales_session_and_allows_only_superadmin(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    values = {"apiKey": "fixture-private"}
    probe = Mock(return_value={"outcome": "available", "total": 89})
    monkeypatch.setattr(sales, "_sales_user", AsyncMock(side_effect=[
        None, {"is_super_admin": False}, {"is_super_admin": True}, {"is_super_admin": True},
    ]))
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    monkeypatch.setattr(sales.iiko_probe, "credentials", Mock(return_value=values))
    monkeypatch.setattr(sales.iiko_rating_probe, "check_catalogue", probe)

    async def run():
        app = web.Application()
        app.add_routes(sales.routes)
        async with TestClient(TestServer(app)) as client:
            url = "/api/sales/iiko/catalogue-check"
            assert (await client.post(url)).status == 403
            assert (await client.post(url)).status == 403
            probe.assert_not_called()
            result = await client.post(url)
            assert result.status == 200 and result.headers["Cache-Control"] == "no-store"
            assert await result.json() == {"outcome": "available", "total": 89}
            limited = await client.post(url)
            assert limited.status == 429 and limited.headers["Retry-After"] == "60"
            probe.assert_called_once_with(values)

    asyncio.run(run())


def test_snapshot_diagnostic_is_superadmin_read_only_and_does_not_call_iiko(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date, datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 12, 15, tzinfo=tz)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    @asynccontextmanager
    async def nothing():
        yield

    conn = Mock(transaction=Mock(side_effect=lambda **kwargs: nothing()))
    pool = Mock()

    @asynccontextmanager
    async def acquire():
        yield conn

    pool.acquire.side_effect = acquire
    pg_pool = Mock(return_value=pool)
    monkeypatch.setattr(sales.db, "get_pool", pg_pool)
    monkeypatch.setattr(sales, "datetime", Clock)
    role = AsyncMock(return_value={"is_super_admin": False})
    monkeypatch.setattr(sales, "_sales_user", role)
    read = AsyncMock(return_value={"name": "Метрополис", "has_snapshot": True, "status": "completed",
                                   "stamp": Clock.now(sales.ZoneInfo("Europe/Moscow")),
                                   "rows_count": 4, "all_missing": 0, "hall_missing": 0,
                                   "all_future": [17], "hall_future": None})
    monkeypatch.setattr(sales, "_plan_hall_methods", AsyncMock(return_value=(["cash"], True)))
    monkeypatch.setattr(sales, "_sales_iiko_snapshot_summary", read)
    provider = Mock(side_effect=AssertionError("must not call iiko"))
    monkeypatch.setattr(sales.iiko_sales, "fetch_card_sales_range", provider)

    def call(day):
        return sales.sales_iiko_snapshot_diagnostic(Request(body={"day": day, "restaurant_key": "m"}))

    async def run():
        assert (await call("2026-12-12")).status == 403
        role.return_value = {"is_super_admin": True}
        assert (await call("2026-12-13")).status == 400
        assert (await call("2026-10-12")).status == 400
        pg_pool.assert_not_called()
        response = await call("2026-12-12")
        assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
        payload = json.loads(response.text)
        assert not payload["historical"]
        assert payload["channels"] == {
            "all": {"reason": "nonzero_later_hour", "invalid_hours": 0, "later_hours": [17]},
            "hall": {"reason": "accepted", "invalid_hours": 0, "later_hours": []},
        }
        read.assert_awaited_once_with(conn, "m", date(2026, 12, 12), ["cash"])
        conn.transaction.assert_called_once_with(isolation="repeatable_read", readonly=True)
        response = await call("2026-12-11")
        payload = json.loads(response.text)
        assert payload["historical"]
        assert payload["channels"]["all"]["reason"] == "different_moscow_day"
        conn.execute.assert_not_called()
        provider.assert_not_called()

    asyncio.run(run())


def test_closed_receipt_evidence_is_scoped_read_only_and_respects_pause(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date, datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 22, 12, tzinfo=tz)

    class Request(dict):
        app = None
        async def json(self):
            return self["body"]

    conn = Mock(fetchrow=AsyncMock(return_value={"name":"Test","iiko_name":"Test","iiko_code":"01"}),
                fetchval=AsyncMock(return_value={"P": "Зал", "Q": "Untrusted"}))
    @asynccontextmanager
    async def acquire():
        yield conn
    pool = Mock(return_value=Mock(acquire=acquire))
    role = AsyncMock(return_value={"is_super_admin": False})
    probe = Mock(return_value={"receipt_evidence": {"state": "not_verified"}})
    pause = AsyncMock(return_value=None)
    monkeypatch.setattr(sales, "datetime", Clock)
    monkeypatch.setattr(sales.db, "get_pool", pool)
    monkeypatch.setattr(sales, "_sales_user", role)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    monkeypatch.setattr(sales.iiko_sales, "preview_receipt_attribution", probe)
    monkeypatch.setattr(sales.iiko_sales_resync, "active_pause_until", pause)
    def call(**change):
        return sales.sales_iiko_source_preview(Request(body={
            "day":"2026-12-21", "restaurant_key":"x", "receipt_evidence":True} | change))
    async def run():
        assert (await call()).status == 403
        role.return_value = {"is_super_admin": True}
        for payload in ({"day":"2026-12-22"}, {"day":"2026-12-14"}, {"restaurant_key":["x","y"]},
                        {"receipt_attribution":True}, {"mapping":{"P":"Киоск"}}, {"receipt_evidence":1}):
            assert (await call(**payload)).status == 400
        pool.assert_not_called()
        conn.fetchrow.return_value = None
        assert (await call()).status == 409
        conn.fetchrow.return_value = {"name":"Test", "iiko_name":"Test", "iiko_code":"01"}
        pause.return_value = Clock.now()
        assert (await call()).status == 429
        probe.assert_not_called()
        pause.return_value = None
        response = await call()
        assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
        probe.assert_called_once_with("Test","01",date(2026,12,21),evidence_mapping={"P":"Зал"})
        conn.execute.assert_not_called()
        conn.executemany.assert_not_called()
        assert (await call()).status == 429
    asyncio.run(run())


def test_closed_order_evidence_is_scoped_read_only_and_respects_pause(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date, datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 22, 12, tzinfo=tz)

    class Request(dict):
        app = None
        async def json(self):
            return self["body"]

    saved = [{"hour": 10, "sales": 100}]
    conn = Mock(fetchrow=AsyncMock(return_value={"name":"Test","iiko_name":"Test","iiko_code":"01"}),
                fetchval=AsyncMock(return_value={"P": "Зал", "Q": "Untrusted"}),
                fetch=AsyncMock(return_value=saved))
    @asynccontextmanager
    async def acquire():
        yield conn
    pool = Mock(return_value=Mock(acquire=acquire))
    role = AsyncMock(return_value={"is_super_admin": False})
    probe = Mock(return_value={"state": "order_totals_mismatch"})
    pause = AsyncMock(return_value=None)
    monkeypatch.setattr(sales, "datetime", Clock)
    monkeypatch.setattr(sales.db, "get_pool", pool)
    monkeypatch.setattr(sales, "_sales_user", role)
    monkeypatch.setattr(sales, "_iiko_next_check", 0)
    monkeypatch.setattr(sales, "_iiko_check_running", False)
    monkeypatch.setattr(sales.iiko_sales_order_evidence, "preview", probe)
    monkeypatch.setattr(sales.iiko_sales_resync, "active_pause_until", pause)
    def call(**change):
        return sales.sales_iiko_source_preview(Request(body={
            "day":"2026-12-21", "restaurant_key":"x", "receipt_order_evidence":True} | change))
    async def run():
        assert (await call()).status == 403
        role.return_value = {"is_super_admin": True}
        for payload in ({"day":"2026-12-22"}, {"day":"2026-12-14"}, {"restaurant_key":["x","y"]},
                        {"receipt_attribution":True}, {"mapping":{"P":"Киоск"}}, {"receipt_order_evidence":1}):
            assert (await call(**payload)).status == 400
        pool.assert_not_called()
        conn.fetchrow.return_value = None
        assert (await call()).status == 409
        conn.fetchrow.return_value = {"name":"Test", "iiko_name":"Test", "iiko_code":"01"}
        pause.return_value = Clock.now()
        assert (await call()).status == 429
        probe.assert_not_called()
        conn.fetch.assert_not_called()
        pause.return_value = None
        response = await call()
        assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
        probe.assert_called_once_with("Test","01",date(2026,12,21),{"P":"Зал"},saved)
        args = conn.fetch.call_args.args
        assert "JOIN sales_iiko_snapshots" in args[0] and "NOT EXISTS" in args[0]
        assert args[1:] == ("x", date(2026,12,21))
        conn.execute.assert_not_called()
        conn.executemany.assert_not_called()
        assert (await call()).status == 429
    asyncio.run(run())
