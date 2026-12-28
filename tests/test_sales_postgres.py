"""Exercise the actual Sales handlers against a disposable PostgreSQL service."""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import asyncpg
import pytest

from routes import sales

ROOT = Path(__file__).resolve().parents[1]
DSN = os.getenv("SALES_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="SALES_TEST_DSN not configured")


def test_sales_postgres_dashboard_plans_and_scope(monkeypatch, tmp_path):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime(2026, 11, 28, 16, 30, tzinfo=ZoneInfo("Europe/Moscow"))
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_ci_" + uuid4().hex
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, address text, sort integer, territory_manager_id bigint, force_status text DEFAULT 'open');
                CREATE TABLE users (user_id bigint PRIMARY KEY, full_name text, position text);
                CREATE TABLE control_guest_identity_history (user_id bigint NOT NULL, full_name text NOT NULL, login text NOT NULL, PRIMARY KEY(user_id,full_name,login));
                INSERT INTO restaurants (key,name,territory_manager_id) VALUES ('a','A',2),('b','B',1),('office','Офис',1),('empty','C',NULL);
                INSERT INTO users (user_id,full_name) VALUES (1,'Admin'),(2,'Manager');
            """)
            for filename in ("002_create_sales_tables.sql", "004_sales_order_type_settings.sql",
                             "023_sales_daily_plans.sql", "036_sales_iiko_pilot.sql", "041_sales_hall_plans.sql",
                             "049_sales_plan_hall_methods.sql"):
                sql = (ROOT / "database" / filename).read_text(encoding="utf-8")
                await conn.execute(sql)
                await conn.execute(sql)
            await conn.execute("""
                INSERT INTO sales_imports (restaurant_key,filename,file_path,uploaded_by,status)
                VALUES ('a','test.xlsx','test',1,'completed');
                INSERT INTO sales_order_type_settings (id,mapping)
                VALUES (1,'{"Cash":"Зал","App":"Доставка"}');
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES
                (1,'a','2026-11-28',8,800,'Cash','{"opening_hour":15,"check_count":8,"reported_discount":100}'),
                (1,'a','2026-11-28',2,200,'App','{"opening_hour":10,"check_count":2,"reported_discount":0}'),
                (1,'a','2026-11-28',3,300,'Cash','{"opening_hour":16,"check_count":3,"reported_discount":0}'),
                (1,'a','2026-11-28',1,99,'Cash','{"opening_hour":"bad"}'),
                (1,'a','2026-11-21',5,500,'Cash','{"opening_hour":15,"check_count":5,"reported_discount":50}'),
                (1,'a','2026-11-21',3,300,'App','{"opening_hour":10,"check_count":3,"reported_discount":0}'),
                (1,'a','2026-11-21',9,900,'Cash','{"opening_hour":16,"check_count":9}'),
                (1,'a','2026-11-27',1,777,'Cash','{"opening_hour":10}'),
                (1,'b','2026-11-28',9,9999,'Secret','{"opening_hour":10}'),
                (1,'office','2026-11-28',1,8888,'Office','{"opening_hour":10}');
            """)
            class Pool:
                @asynccontextmanager
                async def acquire(self):
                    yield conn
            async def allowed(user):
                return None if user.get("is_super_admin") else ([] if user["user_id"] == 99 else ["a", "empty"])
            monkeypatch.setattr(sales.db, "get_pool", lambda app: Pool())
            monkeypatch.setattr(sales, "_allowed_rests", allowed)
            monkeypatch.setattr(sales, "datetime", FixedClock)
            manager = {"user_id": 2, "is_super_admin": False}
            admin = {"user_id": 1, "is_super_admin": True}

            async def call(handler, body, user=manager, status=200):
                response = await handler.__wrapped__(Request(body=body, admin=user))
                assert response.status == status, response.text
                return json.loads(response.text).get("data")

            # Compare actual report queries to the same fixed-clock fixture as the dashboard.
            days = {"current":"2026-11-28","previous":"2026-11-21"}
            async def hourly(cutoff, user=manager):
                result = await call(sales.sales_hourly_comparison, {**days,"cutoff":cutoff}, user)
                return {row["key"]:row for row in result}

            compared = await hourly(16)
            assert set(compared) == {"a", "empty"}
            assert compared["empty"]["current"] is None and compared["empty"]["previous"] is None
            assert compared["a"]["current"] == {"hall":800,"delivery":200,"other":0,"total":1000}
            assert compared["a"]["previous"] == {"hall":500,"delivery":300,"other":0,"total":800}
            for cutoff in (0,10):
                early = await hourly(cutoff)
                assert set(early) == {"a", "empty"}
                assert all(row["current"] is None and row["previous"] is None for row in early.values())
            assert (await hourly(11))["a"]["current"]["total"] == 200
            assert (await hourly(17))["a"]["current"]["total"] == 1300
            assert (await hourly(24))["a"]["previous"]["total"] == 1700
            network = await hourly(16,admin)
            assert set(network) == {"a","b","empty"}
            assert network["b"]["current"]["other"] == 9999
            assert network["b"]["previous"] is None
            for invalid in (-1,25,True,"16"):
                await call(sales.sales_hourly_comparison,{**days,"cutoff":invalid},status=400)

            async def period_report(handler, day, user=manager):
                data = await call(handler, {"date_from":day,"date_to":day},user)
                return {row["key"]:row for row in data}

            current_report = await period_report(sales.sales_order_type_report,"2026-11-28")
            prior_report = await period_report(sales.sales_order_type_report,"2026-11-21")
            assert set(current_report) == {"a", "empty"}
            assert current_report["empty"]["metrics"] is None
            assert current_report["a"]["metrics"] == {
                "total":{"sales":1399,"checks":None},
                "hall":{"sales":1199,"checks":None},
                "delivery":{"sales":200,"checks":2},
            }
            assert prior_report["a"]["metrics"] == {
                "total":{"sales":1700,"checks":17},
                "hall":{"sales":1400,"checks":14},
                "delivery":{"sales":300,"checks":3},
            }
            turnover = await period_report(sales.sales_restaurant_turnover,"2026-11-28")
            assert turnover["a"]["turnover"] == {"total":1399,"hall":1199,"delivery":200}
            assert set(await period_report(sales.sales_order_type_report,"2026-11-28",admin)) == {"a","b","empty"}
            average = await sales.sales_hourly_average.__wrapped__(Request(body={"restaurant_key":"a"},admin=manager))
            assert average.status == 200, average.text
            result = json.loads(average.text)
            saturday = result["days"][5]
            assert saturday["dates"] == ["2026-11-07","2026-11-14","2026-11-21"]
            assert saturday["available"] == ["2026-11-21"]
            assert saturday["hours"][15] == 500
            assert saturday["hours"][16] == 900
            assert result["days"][0]["hours"] == [None]*24
            await call(sales.sales_hourly_average,{"restaurant_key":"b"},status=403)

            directory = await call(sales.sales_restaurants, {})
            assert {r["key"] for r in directory} == {"a", "empty"}
            a = next(r for r in directory if r["key"] == "a")
            assert a["territory_manager_id"] == "2"
            assert a["territory_manager_name"] == "Manager"
            assert next(r for r in directory if r["key"] == "empty")["territory_manager_id"] is None
            assert a["total_records"] > 0 and a["total_sales"] > 0 and a["last_sale_date"]
            summary_fields = {"total_records", "total_sales", "last_sale_date"}
            slim_directory = await call(sales.sales_restaurants, {"directory_only": True})
            assert slim_directory == [{k:v for k,v in row.items() if k not in summary_fields} for row in directory]
            admin_directory = await call(sales.sales_restaurants, {}, admin)
            assert {r["key"] for r in admin_directory} == {"a", "b", "empty"}
            # Closed restaurants disappear from the live catalog but retain historical sales.
            await conn.execute("UPDATE restaurants SET force_status=\'closed\' WHERE key=\'a\'")
            assert {r["key"] for r in await call(sales.sales_restaurants, {})} == {"empty"}
            assert {r["key"] for r in await call(sales.sales_restaurants, {"date_from":"2026-11-21","date_to":"2026-11-21"})} == {"a", "empty"}
            assert {r["key"] for r in await call(sales.sales_restaurants, {"date_from":"2026-11-20","date_to":"2026-11-20"})} == {"empty"}
            assert {r["key"] for r in await call(sales.sales_restaurants, {
                "directory_only":True,"date_from":"2026-11-21","date_to":"2026-11-21",
            })} == {"a", "empty"}
            assert {r["key"] for r in await call(sales.sales_restaurants, {"directory_only":True})} == {"empty"}
            historic = await period_report(sales.sales_restaurant_turnover,"2026-11-21")
            assert historic["a"]["turnover"]["total"] == 1700
            assert (await period_report(sales.sales_restaurant_turnover,"2026-11-20"))["empty"]["turnover"] is None
            await conn.execute("INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method) VALUES (1,\'empty\',\'2026-11-20\',0,0,\'Cash\')")
            zero = await period_report(sales.sales_restaurant_turnover,"2026-11-20")
            assert zero["empty"]["turnover"]["total"] == 0
            await conn.execute("DELETE FROM sales_records WHERE restaurant_key=\'empty\' AND sale_date=\'2026-11-20\'")
            await conn.execute("UPDATE restaurants SET force_status=\'open\' WHERE key=\'a\'")
            # Whole past month and calendar year use saved history, not the live-import window.
            historical = {"period": "custom", "date_from": "2026-11-01", "date_to": "2026-11-27"}
            report = await call(sales.sales_dashboard, historical)
            assert report["overview"]["total_sales"] == 2477
            assert report["overview"]["history_coverage"] == {
                "requested_days": 27, "selected_points": 2, "points_with_data": 1,
                "stored_point_days": 2, "requested_point_days": 54,
            }

            year = {"period": "custom", "date_from": "2025-01-01", "date_to": "2025-12-31"}
            async def mobile_year():
                response = await sales.sales_dashboard_data(
                    Request(), {**year, "mobile_summary": True}, portal_user=manager)
                assert response.status == 200, response.text
                return json.loads(response.text)
            unknown = await mobile_year()
            assert unknown["has_data"] is False and unknown["turnover"] is None
            assert all(row["turnover"] is None for row in unknown["restaurants"])
            await conn.execute("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method)
                VALUES (1,'a','2025-02-01',1,111,'Cash'), (1,'empty','2025-02-01',0,0,'Cash'),
                       (1,'b','2025-02-01',1,444,'Secret'), (1,'office','2025-02-01',1,777,'Office');
                INSERT INTO sales_iiko_snapshots (restaurant_key,sale_date,import_id,fingerprint)
                VALUES ('a','2025-02-02',NULL,'deleted');
            """)
            old = await mobile_year()
            assert old["has_data"] and old["turnover"] == 111
            assert old["history_coverage"] == {
                "requested_days": 365, "selected_points": 2, "points_with_data": 2,
                "stored_point_days": 2, "requested_point_days": 730,
            }
            assert {row["key"]: row["turnover"] for row in old["restaurants"]} == {"a": 111, "empty": 0}
            from datetime import date
            from utils.iiko_sales_history import history_inventory
            inventory = await history_inventory(Pool(), ["a", "empty"], date(2025,2,1), date(2025,2,3))
            assert inventory["a"] == {"requested_days": 3, "stored_days": 1, "protected_snapshot_days": 1,
                                      "missing_days": 1, "missing_ranges": [["2025-02-03", "2025-02-03"]]}
            assert inventory["empty"]["stored_days"] == 1
            await conn.execute("DELETE FROM sales_iiko_snapshots WHERE sale_date='2025-02-02'; "
                               "DELETE FROM sales_records WHERE sale_date='2025-02-01'")
            data = await call(sales.sales_dashboard, {"period": "1d"})
            overview = data["overview"]
            assert overview["total_sales"] == 1000
            assert overview["cutoff_hour"] == 16
            await conn.execute("UPDATE sales_imports SET processed_at='2026-11-28 13:15:00+00' WHERE id=1")
            expected_live = {"date":"2026-11-28","turnover":1300,"loaded_at":"16:15",
                             "channels":[{"type":"Доставка","sales":200,"has_activity":True},
                                         {"type":"Зал","sales":1100,"has_activity":True}]}
            latest = await call(sales.sales_dashboard, {"period":"1d","live_turnover":"only"})
            baseline_revision = latest["live_today"]["closed_revision"]
            assert len(baseline_revision) == 64
            assert latest == {"live_today": {**expected_live, "closed_revision": baseline_revision}}
            with_live = await call(sales.sales_dashboard, {"period":"1d","live_turnover":"include"})
            assert with_live["overview"]["live_today"] == {**expected_live, "closed_revision": baseline_revision}
            assert with_live["overview"]["total_sales"] == 1000
            assert with_live["overview"]["previous_metrics"]["total_sales"] == 800
            async def home(user=manager):
                result = await sales.sales_dashboard_data(
                    Request(), {"period": "1d", "mobile_summary": True},
                    portal_user=user, home_preview=True)
                assert result.status == 200
                return json.loads(result.text)

            home_queries, full_queries = [], []
            with conn.query_logger(home_queries.append):
                compact = await home()
                await asyncio.sleep(0)
            with conn.query_logger(full_queries.append):
                full = json.loads((await sales.sales_dashboard_data(
                    Request(), {"period": "1d", "mobile_summary": True}, portal_user=manager)).text)
                await asyncio.sleep(0)
            assert len(home_queries) == 3   # Directory, live turnover, two closed days.
            assert len(full_queries) >= 9   # Includes the full multi-widget and monthly analytics.
            assert set(compact) == {"date_from", "date_to", "turnover", "has_data", "cutoff_hour",
                                    "previous_date_from", "previous_date_to", "previous_turnover",
                                    "timeline", "live_today"}
            assert all(compact[k] == full[k] for k in compact if k != "live_today")
            assert compact["live_today"] == {"date": "2026-11-28", "turnover": 1300, "loaded_at": "16:15"}
            assert compact["turnover"] == 1000 and compact["previous_turnover"] == 800
            assert (await home(admin))["turnover"] == 10999  # Network, but never office.
            restricted = await home({"user_id": 99, "is_super_admin": False})
            assert not restricted["has_data"] and restricted["live_today"]["turnover"] is None
            assert restricted["previous_turnover"] is None and restricted["timeline"] == []
            live_hall = await call(sales.sales_dashboard, {"period":"1d","channel":"hall","live_turnover":"only"})
            assert live_hall["live_today"]["turnover"] == 1100
            live_empty = await call(sales.sales_dashboard, {"period":"1d","restaurant_key":"empty","live_turnover":"only"})
            assert live_empty["live_today"]["turnover"] is None
            assert live_empty["live_today"]["channels"] == []
            await call(sales.sales_dashboard, {"period":"1d","restaurant_key":"b","live_turnover":"only"}, status=403)
            await call(sales.sales_dashboard, {"period":"7d","live_turnover":"only"}, status=400)
            await conn.execute("""
                UPDATE sales_order_type_settings SET mapping=mapping || '{"App payment":"Приложение","Kiosk payment":"Киоск"}'::jsonb
                WHERE id=1
            """)
            ids = await conn.fetch("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES (1,'a','2026-11-28',1,12.15,'App payment','{"opening_hour":16}'),
                       (1,'a','2026-11-28',1,8.35,'Kiosk payment','{"opening_hour":16}')
                RETURNING id
            """)
            fresh = await call(sales.sales_dashboard, {"period":"1d","live_turnover":"include"})
            assert fresh["overview"]["total_sales"] == 1000
            assert fresh["overview"]["live_today"]["turnover"] == 1320.50
            live_by_type = {row["type"]:row["sales"] for row in fresh["overview"]["live_today"]["channels"]}
            assert live_by_type == {"Приложение":12.15,"Киоск":8.35,"Зал":1100,"Доставка":200}
            fresh_revision=fresh["overview"]["live_today"]["closed_revision"]
            # Channel configuration changed once; new records solely in the open
            # hour must not force another closed-view refresh.
            open_only = await conn.fetchval("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES (1,'a','2026-11-28',1,21.50,'Cash','{"opening_hour":16}') RETURNING id
            """)
            current = (await call(sales.sales_dashboard, {"period":"1d","live_turnover":"only"}))["live_today"]
            assert current["turnover"] == 1342
            assert current["closed_revision"] == fresh_revision
            late = await conn.fetchval("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES (1,'a','2026-11-28',1,0,'Cash','{"opening_hour":15}') RETURNING id
            """)
            current = (await call(sales.sales_dashboard, {"period":"1d","live_turnover":"only"}))["live_today"]
            assert current["turnover"] == 1342
            assert current["closed_revision"] != fresh_revision  # even if turnover did not change
            await conn.execute("DELETE FROM sales_records WHERE id=ANY($1::int[])",[open_only, late])
            await conn.execute("DELETE FROM sales_records WHERE id=ANY($1::int[])",[r["id"] for r in ids])

            assert overview["checks"] == 10
            assert overview["avg_check"] == 100
            assert overview["discounts"] == 100
            assert overview["previous_metrics"]["total_sales"] == 800
            assert overview["previous_metrics"]["delivery_sales"] == 300
            assert data["previous_total_sales"] == 800
            assert {r["key"] for r in data["executive_restaurants"]} == {"a", "empty"}
            assert next(r for r in data["executive_restaurants"] if r["key"]=="empty")["current"] is None
            rows = {r["key"]: r for r in data["executive_restaurants"]}
            assert rows["a"]["current"]["sales"] == 1000
            assert rows["a"]["current"]["hall_checks"] == 8
            assert rows["a"]["current"]["delivery_checks"] == 2
            assert rows["a"]["current"]["hall_avg_check"] == 100
            assert rows["a"]["previous"]["delivery_checks"] == 3
            assert rows["a"]["previous"]["sales"] == 800
            assert data["turnover_chart"]["points"][16]["has_data"] is False
            assert data["turnover_chart"]["points"][16]["previous_has_data"] is False
            assert data["turnover_chart"]["points"][15]["total"] == 800
            assert data["turnover_chart"]["points"][15]["previous"]["total"] == 500
            point = data["turnover_chart"]["points"][15]
            assert point["checks"] == 8 and point["discounts"] == 100
            assert point["previous"]["checks"] == 5 and point["previous"]["discounts"] == 50
            assert data["turnover_chart"]["points"][10]["discounts"] == 0

            assert next(r for r in data["by_restaurant"] if r["key"] == "a")["total_sales"] == 1000
            await call(sales.sales_dashboard, {"period":"1d","restaurant_key":"b"}, status=403)
            await call(sales.sales_dashboard, {"period":"1d","restaurant_keys":["a","b"]}, status=403)
            empty = await call(sales.sales_dashboard, {"period":"1d","restaurant_keys":[]})
            assert empty["overview"]["has_data"] is False
            assert not empty["executive_restaurants"]
            all_data = await call(sales.sales_dashboard, {"period":"1d"}, admin)
            assert all_data["overview"]["total_sales"] == 10999
            assert all_data["turnover_chart"]["points"][10]["checks"] is None
            assert all_data["turnover_chart"]["points"][10]["discounts"] is None
            # The channel restriction must apply to current, prior, restaurant,
            # hourly and KPI aggregates, not just the rendered chart.
            hall = await call(sales.sales_dashboard, {"period":"1d","channel":"hall"})
            assert hall["overview"]["channel"] == "hall"
            assert hall["overview"]["total_sales"] == 800
            assert hall["overview"]["checks"] == 8
            assert hall["overview"]["discounts"] == 100
            assert hall["overview"]["previous_metrics"]["total_sales"] == 500
            assert hall["previous_total_sales"] == 500
            assert hall["turnover_chart"]["points"][10]["has_data"] is False
            assert hall["turnover_chart"]["points"][15]["total"] == 800
            assert hall["turnover_chart"]["points"][15]["previous"]["total"] == 500
            assert next(r for r in hall["executive_restaurants"] if r["key"]=="a")["current"]["sales"] == 800
            delivery = await call(sales.sales_dashboard, {"period":"1d","channel":"delivery"})
            assert delivery["overview"]["total_sales"] == 200
            assert delivery["overview"]["checks"] == 2
            assert delivery["overview"]["previous_metrics"]["total_sales"] == 300
            assert delivery["overview"]["avg_check"] == 100
            other = await call(sales.sales_dashboard, {"period":"1d","channel":"other"})
            assert other["overview"]["has_data"] is False
            other_admin = await call(sales.sales_dashboard, {"period":"1d","channel":"other"}, admin)
            assert other_admin["overview"]["total_sales"] == 9999
            await call(sales.sales_dashboard, {"period":"1d","channel":"delivery","restaurant_key":"b"}, status=403)
            await call(sales.sales_dashboard, {"period":"1d","channel":"invalid"}, status=400)


            day = {"date_from":"2026-11-28","date_to":"2026-11-28"}
            settings = await call(sales.sales_order_type_settings, {"action":"get",**day})
            assert settings["turnover"]["methods"] == {"Cash":1199,"App":200}
            assert "Secret" not in settings["methods"]
            await call(sales.sales_order_type_settings, {"action":"save","mapping":{}}, status=403)
            # Reject non-object bodies and invalid channel mappings without changing storage.
            original_mapping = await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id=1")
            for malformed in (None, [], "bad", 1, {"action":"unknown"},
                              {"action":"save","mapping":{"Cash":"invalid"}},
                              {"action":"save","mapping":{"":"Зал"}},
                              {"action":"save","mapping":[]},
                              {"date_from":"2026-11-29","date_to":"2026-11-28"}):
                await call(sales.sales_order_type_settings, malformed, admin, 400)
            assert await conn.fetchval("SELECT mapping FROM sales_order_type_settings WHERE id=1") == original_mapping
            changed = {"Cash":"Доставка","App":"Зал"}
            await call(sales.sales_order_type_settings, {"action":"save","mapping":changed}, admin)
            settings = await call(sales.sales_order_type_settings, {"action":"get",**day})
            assert settings["mapping"] == changed and settings["can_edit"] is False
            changed_hall = await call(sales.sales_dashboard, {"period":"1d","channel":"hall"})
            assert changed_hall["overview"]["total_sales"] == 200
            changed_delivery = await call(sales.sales_dashboard, {"period":"1d","channel":"delivery"})
            assert changed_delivery["overview"]["total_sales"] == 800
            await call(sales.sales_order_type_settings, {"action":"save","mapping":{"Cash":"Приложение","App":"Киоск"}}, admin)
            new_channels = await call(sales.sales_dashboard, {"period":"1d"})
            assert new_channels["overview"]["total_sales"] == 1000
            points = [p for p in new_channels["turnover_chart"]["points"] if p["has_data"]]
            assert sum(p["app"] for p in points) == 800
            assert sum(p["kiosk"] for p in points) == 200
            assert sum(p["hall"] + p["delivery"] for p in points) == 0
            channel_rows = {row["type"]:row for row in new_channels["by_order_type"]}
            assert channel_rows["Приложение"]["sales"] == 800 and channel_rows["Приложение"]["has_activity"] is True
            assert channel_rows["Киоск"]["sales"] == 200 and channel_rows["Киоск"]["has_activity"] is True
            assert channel_rows["Зал"]["sales"] == 0 and channel_rows["Зал"]["has_activity"] is False
            assert next(r for r in new_channels["executive_restaurants"] if r["key"] == "a")["current"]["kiosk"] == 200
            assert (await call(sales.sales_dashboard, {"period":"1d","channel":"app"}))["overview"]["total_sales"] == 800
            assert (await call(sales.sales_dashboard, {"period":"1d","channel":"kiosk"}))["overview"]["total_sales"] == 200
            assert (await call(sales.sales_dashboard, {"period":"1d","channel":"other"}))["overview"]["has_data"] is False
            await call(sales.sales_order_type_settings, {"action":"save","mapping":{"Cash":"Касса","App":"Доставка"}}, admin)
            restored=await call(sales.sales_order_type_settings, {"action":"get",**day})
            assert restored["mapping"] == {"Cash":"Зал","App":"Доставка"}
            plans = await call(sales.sales_plans, {"action":"get",**day})
            assert all(r["plan"] is None for r in plans["restaurants"])
            await call(sales.sales_plans, {"action":"save","restaurant_key":"a","amount":"2000",**day}, status=403)
            await call(sales.sales_plans, {"action":"save","restaurant_key":"a","amount":"2000",**day}, admin)
            await call(sales.sales_plans, {"action":"save","restaurant_key":"a","amount":"2500.50",**day}, admin)
            assert await conn.fetchval("SELECT COUNT(*) FROM sales_daily_plans") == 1
            plans = await call(sales.sales_plans, {"action":"get",**day})
            rows = {r["key"]:r for r in plans["restaurants"]}
            assert rows["a"]["plan"] == 2500.5
            assert rows["a"]["actual"] == 1399
            assert rows["empty"]["plan"] is None and rows["empty"]["actual"] is None
            # A present zero is comparable, unlike a missing or failed load.
            await conn.execute("""
                INSERT INTO sales_daily_plans(restaurant_key,plan_date,amount,updated_by)
                VALUES ('empty','2026-11-28',500,1);
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES (1,'empty','2026-11-28',0,0,'Cash','{"opening_hour":14,"check_count":0}');
            """)
            zero = {r["key"]: r for r in (await call(sales.sales_plans, day))["restaurants"]}["empty"]
            assert (zero["plan"], zero["actual"], zero["actual_days"]) == (500, 0, 1)
            assert (await hourly(16))["empty"]["current"]["total"] == 0
            zero_metrics = (await period_report(sales.sales_order_type_report,"2026-11-28"))["empty"]["metrics"]
            assert zero_metrics["total"] == {"sales":0,"checks":0}
            data_zero = await call(sales.sales_dashboard, {"period":"1d"})
            assert next(r for r in data_zero["executive_restaurants"] if r["key"]=="empty")["current"]["sales"] == 0
            await conn.execute("UPDATE restaurants SET force_status='temporarily_closed' WHERE key='empty'")
            assert set(await hourly(16)) == {"a"}
            assert set(r["key"] for r in (await call(sales.sales_plans, day))["restaurants"]) == {"a"}
            assert set(r["key"] for r in (await call(sales.sales_dashboard, {"period":"1d"}))["executive_restaurants"]) == {"a"}
            await conn.execute("""
                UPDATE restaurants SET force_status='open' WHERE key='empty';
                DELETE FROM sales_daily_plans WHERE restaurant_key='empty';
                DELETE FROM sales_records WHERE restaurant_key='empty';
            """)
            month = {"channel":"hall","date_from":"2026-11-01","date_to":"2026-11-30",
                     "restaurant_key":"a","amount":"3100.01"}
            await call(sales.sales_plans, {"action":"preview_month",**month}, status=403)
            preview = await call(sales.sales_plans, {"action":"preview_month",**month}, admin)
            assert len(preview["days"]) == 30
            assert await conn.fetchval("SELECT COUNT(*) FROM sales_hall_daily_plans") == 0
            await call(sales.sales_plans, {"action":"save_month",**month,"version":preview["version"]}, admin)
            assert str(await conn.fetchval("SELECT SUM(amount) FROM sales_hall_daily_plans")) == "3100.01"
            assert await conn.fetchval("SELECT COUNT(*) FROM sales_daily_plans") == 1
            await call(sales.sales_plans, {"action":"save_month",**month,"version":preview["version"],"replace":True}, admin,409)
            up = await call(sales.sales_plans, {"action":"preview_month",**month}, admin)
            assert up["existing_days"] == 30
            await call(sales.sales_plans, {"action":"save_month",**month,"version":up["version"]}, admin,409)
            hall_plan = await call(sales.sales_plans, {"action":"get","channel":"hall",**day})
            assert next(r for r in hall_plan["restaurants"] if r["key"]=="a")["actual"] == 1199
            assert hall_plan["hall_configured"] is False
            mapping = {"Cash":"Касса","App":"Приложение","Kiosk":"Киоск","Courier":"Доставка"}
            await conn.execute("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES (1,'a','2026-11-28',2,75,'Kiosk','{"opening_hour":10}'),
                       (1,'a','2026-11-28',2,500,'Courier','{"opening_hour":10}')
            """)
            for invalid in (["Cash","Cash"], ["Secret"], [1], None):
                await call(sales.sales_order_type_settings, {
                    "action":"save","mapping":mapping,"hall_methods":invalid,
                }, admin, 400)
            await call(sales.sales_order_type_settings, {
                "action":"save", "mapping":mapping, "hall_methods":["Cash","App","Kiosk"]
            }, admin)
            configured = await call(sales.sales_order_type_settings, {"action":"get",**day})
            assert configured["hall_configured"] is True
            assert configured["hall_methods"] == ["App","Cash","Kiosk"]
            plan = await call(sales.sales_plans, {"action":"get","channel":"hall",**day})
            row = next(r for r in plan["restaurants"] if r["key"]=="a")
            assert plan["hall_configured"] is True and row["actual"] == 1474 and row["actual_days"] == 1
            prev = await call(sales.sales_plans, {"action":"get","channel":"hall",
                                                 "date_from":"2026-11-21","date_to":"2026-11-21"})
            assert next(r for r in prev["restaurants"] if r["key"]=="a")["actual"] == 1700
            assert (await period_report(sales.sales_restaurant_turnover,"2026-11-28"))["a"]["turnover"]["hall"] == 1199
            assert (await period_report(sales.sales_restaurant_turnover,"2026-11-28"))["a"]["turnover"]["total"] == 1974
            # A legacy edit to a channel mapping must not reset hall membership.
            await call(sales.sales_order_type_settings, {"action":"save","mapping":mapping}, admin)
            kept = await call(sales.sales_order_type_settings, {"action":"get",**day})
            assert kept["hall_methods"] == configured["hall_methods"]
            await call(sales.sales_order_type_settings, {"action":"save","mapping":mapping,"hall_methods":[]}, admin)
            empty = await call(sales.sales_plans, {"action":"get","channel":"hall",**day})
            assert empty["hall_configured"] is True
            assert next(r for r in empty["restaurants"] if r["key"]=="a")["actual"] is None
            await conn.execute("DELETE FROM sales_records WHERE payment_method IN ('Kiosk','Courier')")
            await call(sales.sales_plans, {"action":"get","restaurant_key":"b",**day}, status=403)
            await call(sales.sales_plans, {"action":"save","restaurant_key":"office","amount":"10",**day}, admin,403)
            partial = await call(sales.sales_plans, {"action":"get","date_from":"2026-11-27","date_to":"2026-11-28"})
            assert partial["days"] == 2
            assert next(r for r in partial["restaurants"] if r["key"]=="a")["plan_days"] == 1
            # Actual XLSX response: imported formula-like text must be literal,
            # and a scoped user must not receive records from other restaurants.
            from io import BytesIO
            from openpyxl import load_workbook
            await conn.execute("UPDATE sales_records SET product_name=$1 WHERE restaurant_key='a'", "=1+1")
            response = await sales.export_sales.__wrapped__(Request(body=day, admin=manager))
            assert response.status == 200
            workbook = load_workbook(BytesIO(response.body))
            try:
                sheet = workbook.active
                assert sheet.max_row == 5
                for row in list(sheet.iter_rows())[1:]:
                    assert row[2].value == "a"
                    assert row[4].value == "=1+1"
                    assert row[4].data_type == "s"
            finally:
                workbook.close()
            forbidden = await sales.export_sales.__wrapped__(Request(body={**day, "restaurant_key":"b"}, admin=manager))
            assert forbidden.status == 403

            # Cross-module privacy: former guest identity remains hidden in imported
            # employee names and import history, including after changing position.
            await conn.execute("""
                INSERT INTO control_guest_identity_history VALUES (1,'Synthetic Private Name','private-login');
                UPDATE sales_records SET employee_name=' PRIVATE-LOGIN ' WHERE restaurant_key='a' AND sale_date='2026-11-28' AND total_amount=800;
                UPDATE sales_records SET employee_name='Synthetic Private Name' WHERE restaurant_key='a' AND sale_date='2026-11-28' AND total_amount=200;
                UPDATE sales_records SET employee_name='Ordinary Employee' WHERE restaurant_key='a' AND sale_date='2026-11-28' AND total_amount=300;
                UPDATE sales_imports SET filename='Synthetic Private Name.xlsx',error_message='private-login' WHERE id=1;
                UPDATE users SET position='Тайный гость' WHERE user_id=1;
            """)
            for actor in (manager,admin):
                private = await call(sales.sales_dashboard,{"period":"1d"},actor)
                imported = next(i for i in private["imports"] if i["id"]==1)
                assert imported["filename"] == "Отчёт"
                assert imported["uploader_name"] is None and imported["error_message"] is None
                records = await call(sales.sales_records,{"restaurant_key":"a",**day},actor)
                employee_by_sales = {row["total_amount"]:row["employee_name"] for row in records["records"]}
                assert employee_by_sales[800] is None and employee_by_sales[200] is None
                assert employee_by_sales[300] == "Ordinary Employee"
                exported = await sales.export_sales.__wrapped__(Request(body={"restaurant_key":"a",**day},admin=actor))
                assert exported.status == 200
                private_book = load_workbook(BytesIO(exported.body))
                try:
                    employees = {row[7].value:row[11].value for row in list(private_book.active.iter_rows())[1:]}
                    assert employees[800] is None and employees[200] is None
                    assert employees[300] == "Ordinary Employee"
                finally:
                    private_book.close()
            private_directory = await call(sales.sales_restaurants,{},admin)
            hidden = next(r for r in private_directory if r["key"]=="b")
            assert hidden["territory_manager_id"] is None and hidden["territory_manager_name"] is None
            slim_private_directory = await call(sales.sales_restaurants, {"directory_only":True}, admin)
            assert next(r for r in slim_private_directory if r["key"]=="b") == {
                k:v for k,v in hidden.items() if k not in summary_fields
            }
            for handler in (sales.sales_restaurant_turnover,sales.sales_order_type_report):
                hidden = next(r for r in await call(handler,day,admin) if r["key"]=="b")
                assert hidden["territory_manager_id"] is None and hidden["territory_manager_name"] is None
            hidden = next(r for r in await call(sales.sales_hourly_comparison,{"current":"2026-11-28","previous":"2026-11-21","cutoff":16},admin) if r["key"]=="b")
            assert hidden["territory_manager_id"] is None and hidden["territory_manager_name"] is None
            await conn.execute("UPDATE users SET position=NULL WHERE user_id=1")
            historic = await call(sales.sales_dashboard,{"period":"1d"},admin)
            assert next(i for i in historic["imports"] if i["id"]==1)["uploader_name"] is None
            # Restore test fixture for upload/replacement assertions below.
            await conn.execute("""
                DELETE FROM control_guest_identity_history WHERE user_id=1;
                UPDATE sales_records SET employee_name=NULL WHERE restaurant_key='a';
                UPDATE sales_imports SET filename='test.xlsx',error_message=NULL WHERE id=1;
            """)

            # Exercise real XLSX parsing, upload, replacement and deletion
            # with PostgreSQL, not pre-seeded records or mocked write queries.
            from aiohttp.web import FileField
            from multidict import CIMultiDict, CIMultiDictProxy
            from openpyxl import Workbook
            from openpyxl.chart import BarChart, Reference
            from openpyxl.drawing.image import Image as SheetImage
            from PIL import Image

            class UploadRequest(Request):
                async def post(self):
                    return self["form"]

            monkeypatch.setattr(sales, "_upload_dir", lambda: str(tmp_path))

            def report_bytes(rows):
                book = Workbook()
                sheet = book.active
                sheet.append(["Учетный день", "Торговое предприятие", "Тип оплаты",
                              "Сумма со скидкой", "Количество чеков", "Час открытия"])
                for row in rows:
                    sheet.append(row)
                photo = BytesIO()
                Image.new("RGB", (8, 8), "white").save(photo, format="PNG")
                sheet.add_image(SheetImage(photo), "H1")
                chart = BarChart()
                chart.add_data(Reference(sheet, min_col=4, min_row=2, max_row=2))
                book.create_chartsheet("Chart", index=0).add_chart(chart)
                book.active = sheet
                stream = BytesIO()
                book.save(stream)
                book.close()
                return stream.getvalue()

            async def upload(payload, user=admin, key="a", status=200):
                field = FileField("file", "iiko.xlsx", BytesIO(payload),
                                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  CIMultiDictProxy(CIMultiDict()))
                with monkeypatch.context() as patch:
                    patch.setattr(Image, "open", lambda *a, **kw: pytest.fail("embedded image opened"))
                    patch.setattr("openpyxl.reader.excel.find_images",
                                  lambda *a: pytest.fail("drawing opened"))
                    response = await sales.upload_sales_file.__wrapped__(
                        UploadRequest(form={"file":field, "restaurant_key":key}, admin=user, user=user))
                assert response.status == status, response.text
                return json.loads(response.text).get("import_id")

            async def delete(import_id, user=admin, status=200):
                response = await sales.delete_sales_import.__wrapped__(
                    Request(body={"import_id":import_id}, admin=user))
                assert response.status == status, response.text
                return json.loads(response.text)

            async def snapshot(table, date_column):
                # Table names are fixed test constants, never external input.
                rows = await conn.fetch(
                    f"SELECT restaurant_key, {date_column}::text AS day, "
                    f"SUM({'total_amount' if table == 'sales_records' else 'total_sales'}) AS amount "
                    f"FROM {table} WHERE {date_column} BETWEEN '2026-11-25' AND '2026-11-26' "
                    f"GROUP BY restaurant_key, {date_column}")
                return {(r["restaurant_key"],r["day"]):int(r["amount"]) for r in rows}

            async def assert_snapshot(expected):
                assert await snapshot("sales_records","sale_date") == expected
                assert await snapshot("sales_daily_summary","summary_date") == expected

            original = report_bytes([
                ["2026-11-25","A","Cash",100,1,10],
                ["2026-11-25","B","Cash",300,3,10],
                ["2026-11-26","A","App",400,4,11],
            ])
            first = await upload(original)
            assert first
            expected = {("a","2026-11-25"):100, ("b","2026-11-25"):300,
                        ("a","2026-11-26"):400}
            await assert_snapshot(expected)
            # A manager cannot delete an import containing another territory.
            await delete(first, manager, 403)
            await upload(original, manager, key="b", status=403)
            await assert_snapshot(expected)

            corrected = report_bytes([["2026-11-25","A","Cash",250,2,10]])
            second = await upload(corrected)
            expected[("a","2026-11-25")] = 250
            await assert_snapshot(expected)
            third = await upload(corrected)
            assert len({first,second,third}) == 3
            await assert_snapshot(expected)
            assert await conn.fetchval("SELECT status FROM sales_imports WHERE id=$1", second) == "replaced"
            assert await conn.fetchval("SELECT status FROM sales_imports WHERE id=$1", first) == "completed"

            assert (await delete(second))["deleted_records"] == 0
            await assert_snapshot(expected)
            # Removing the old multi-restaurant import cannot erase its newer
            # replacement, but must remove the two rows it still owns.
            assert (await delete(first))["deleted_records"] == 2
            await assert_snapshot({("a","2026-11-25"):250})
            assert (await delete(third))["deleted_records"] == 1
            await assert_snapshot({})
            await delete(third, status=404)
            # Previously loaded dates outside the test import remain intact.
            assert await conn.fetchval(
                "SELECT SUM(total_amount) FROM sales_records WHERE restaurant_key='a' AND sale_date='2026-11-28'") == 1399

            # At 00:13 MSK the first hour has not closed. A prior day's
            # 1399 ₽ must not be used, and one empty marker cannot prove zero
            # for a two-restaurant selection.
            class MidnightClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    value = datetime(2026, 11, 29, 0, 13, tzinfo=ZoneInfo("Europe/Moscow"))
                    return value.astimezone(tz) if tz else value.replace(tzinfo=None)

            monkeypatch.setattr(sales, "datetime", MidnightClock)
            async def mobile(**options):
                response = await sales.sales_dashboard_data(Request(), {
                    "period":"1d", "mobile_summary":True, "restaurant_keys":["a","empty"], **options,
                }, portal_user=manager)
                assert response.status == 200, response.text
                return json.loads(response.text)

            before = await mobile()
            assert before["date_from"] == before["date_to"] == "2026-11-29"
            assert before["cutoff_hour"] == 0 and not before["has_data"]
            assert before["live_today"]["turnover"] is None
            assert not (await home())["has_data"]
            assert before["metrics"] == {"checks":None,"avg_check":None,"discount_share":None}
            assert (await mobile(period="yesterday"))["turnover"] == 1399
            assert (await mobile(period="custom", date_from="2026-11-28", date_to="2026-11-28"))["turnover"] == 1399

            await conn.execute((ROOT / "database/040_sales_iiko_unknown_metrics.sql").read_text(encoding="utf-8"))
            async def empty_marker(key):
                await conn.execute("""
                    INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,extra_data)
                    VALUES (1,$1,'2026-11-29',NULL,0,'{"opening_hour":0,"iiko_confirmed_empty":true,"check_count":0}')
                """, key)
            await empty_marker("a")
            partial = await mobile()
            assert not partial["has_data"] and partial["live_today"]["turnover"] is None
            assert partial["metrics"] == before["metrics"]
            assert not (await home())["has_data"]
            assert (await home())["live_today"]["turnover"] is None
            assert (await mobile(restaurant_keys=["a"]))["live_today"]["confirmed_empty"] is True
            await empty_marker("empty")
            known = await mobile()
            assert known["has_data"] and known["turnover"] == 0
            assert known["metrics"] == {"checks":0,"avg_check":None,"discount_share":0}
            assert known["live_today"]["turnover"] == 0 and known["live_today"]["confirmed_empty"] is True
            compact_zero = await home()
            assert compact_zero["has_data"] and compact_zero["live_today"]["confirmed_empty"] is True
            assert compact_zero["turnover"] == compact_zero["live_today"]["turnover"] == 0
            assert known["live_today"]["closed_revision"] != partial["live_today"]["closed_revision"]
            assert (await mobile(mobile_refresh=True))["live_today"] == known["live_today"]
            assert all(row["current"]["discount_share"] == 0 for row in known["comparisons"])

            # A partial restaurant/day must preserve the independently verified
            # total and show only complete payment hours as partial channel evidence.
            await conn.execute("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES
                (1,'a','2026-10-10',NULL,40,'Cash','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":2,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-10',NULL,60,'Courier','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-10',NULL,100,'Cash','{"opening_hour":11,"iiko_hour_checks_contribution":3,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-10',NULL,100,'Courier','{"opening_hour":11,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}')
            """)
            partial_checks = await mobile(period="custom", date_from="2026-10-10",
                                          date_to="2026-10-10", restaurant_keys=["a"])
            assert partial_checks["turnover"] == 300
            assert partial_checks["metrics"]["checks"] == 5
            channel_rows = {row["key"]: row for row in partial_checks["channels"]}
            for name in ("hall", "delivery"):
                assert channel_rows[name]["checks"] is None
                assert channel_rows[name]["checks_coverage"] == dict(
                    confirmed_checks=None, confirmed_points=0, points_with_rows=1, confirmed_partial_checks=1)

            # Point a has no Kiosk or unmapped rows but has an incomplete iiko
            # hour. Point empty has a truly confirmed zero Hall count and
            # complete Kiosk/unmapped counts. The network cannot claim these
            # existing channels are complete or invent activity for point a.
            await conn.execute("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES
                (1,'empty','2026-10-10',NULL,80,'Kiosk','{"opening_hour":10,"check_count":2,"iiko_hour_checks_contribution":3,"iiko_hour_discount_contribution":"0"}'),
                (1,'empty','2026-10-10',NULL,20,'Mystery','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'empty','2026-10-10',NULL,10,'Cash','{"opening_hour":10,"check_count":0,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}')
            """)
            both=dict(period="custom",date_from="2026-10-10",date_to="2026-10-10",restaurant_keys=["a","empty"])
            network=await mobile(**both)
            assert network["turnover"]==410 and network["metrics"]["checks"]==8
            ch={x["key"]:x for x in network["channels"]}
            for name,count in (("kiosk",2),("other",1)):
                assert ch[name]["checks"] is None
                assert ch[name]["checks_coverage"]==dict(confirmed_checks=count,confirmed_points=1,
                                                         points_with_rows=1,unassessed_points=1)
            assert ch["hall"]["checks"] is None
            assert ch["hall"]["checks_coverage"]==dict(confirmed_checks=0,confirmed_points=1,
                                                        points_with_rows=2,confirmed_partial_checks=1)
            rows={x["key"]:x["current"] for x in network["comparisons"]}
            assert rows["a"]["checks"]==5 and rows["a"]["kiosk_checks"] is None and rows["a"]["other_checks"] is None
            assert rows["empty"]["hall_checks"]==0 and rows["empty"]["kiosk_checks"]==2
            selected=await mobile(**both,channel="kiosk")
            assert selected["turnover"]==80 and selected["metrics"]["checks"] is None
            assert next(x for x in selected["channels"] if x["key"]=="kiosk")["checks_coverage"]==ch["kiosk"]["checks_coverage"]
            full=await mobile(**{**both,"restaurant_keys":["empty"]},channel="kiosk")
            assert full["turnover"]==80 and full["metrics"]["checks"]==2

            desktop=await call(sales.sales_dashboard,both)
            assert desktop["overview"]["total_sales"]==410 and desktop["overview"]["checks"]==8
            exe={x["key"]:x["current"] for x in desktop["executive_restaurants"]}
            assert exe["a"]["checks"]==5 and exe["a"]["kiosk_checks"] is None and exe["a"]["other_checks"] is None
            assert exe["a"]["iiko_check_coverage_incomplete"] is True and not exe["a"].get("kiosk_has_activity")
            assert exe["empty"]["hall_checks"]==0 and exe["empty"]["kiosk_checks"]==2
            desktop_selected=await call(sales.sales_dashboard,{**both,"channel":"kiosk"})
            assert desktop_selected["overview"]["total_sales"]==80 and desktop_selected["overview"]["checks"] is None
            desktop_full=await call(sales.sales_dashboard,{**both,"restaurant_keys":["empty"],"channel":"kiosk"})
            assert desktop_full["overview"]["total_sales"]==80 and desktop_full["overview"]["checks"]==2

            # A corrupted/older saved iiko hour must never look confirmed:
            # +1 check in hour 11 and -1 in hour 12 balance at day level,
            # but cannot be moved between hours or distributed by revenue.
            await conn.execute("""
                INSERT INTO sales_records (import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                VALUES
                (1,'a','2026-10-11',NULL,40,'Cash','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":4,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-11',NULL,60,'Courier','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-11',NULL,50,'App','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-11',NULL,25,'Kiosk','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-11',NULL,100,'Cash','{"opening_hour":11,"check_count":4,"iiko_hour_checks_contribution":3,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-11',NULL,100,'Courier','{"opening_hour":11,"check_count":0,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-11',NULL,100,'Cash','{"opening_hour":12,"check_count":2,"iiko_hour_checks_contribution":3,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-11',NULL,100,'Courier','{"opening_hour":12,"check_count":0,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-12',NULL,40,'Cash','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":4,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-12',NULL,60,'Courier','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-12',NULL,50,'App','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-12',NULL,25,'Kiosk','{"opening_hour":10,"check_count":1,"iiko_hour_checks_contribution":0,"iiko_hour_discount_contribution":"0"}'),
                (1,'a','2026-10-13',2,80,'Cash','{"source_restaurant":"A"}'),
                (1,'a','2026-10-14',NULL,70,'Cash','{"opening_hour":10,"check_count":7}')
            """)
            await conn.execute("""INSERT INTO sales_iiko_snapshots (restaurant_key,sale_date,import_id,fingerprint)
                VALUES ('a','2026-10-14',1,repeat('e',64))""")
            async def historical(day,**extra):
                return await mobile(period="custom",date_from=day,date_to=day,restaurant_keys=["a"],**extra)
            bad=await historical("2026-10-11")
            assert bad["turnover"]==575 and bad["metrics"]["checks"]==10
            for name in ("hall","delivery","app","kiosk"):
                ch=next(x for x in bad["channels"] if x["key"]==name)
                assert ch["checks"] is None
                assert ch["checks_coverage"]==dict(confirmed_checks=None,confirmed_points=0,
                    points_with_rows=1,confirmed_partial_checks=1)
            filtered=await historical("2026-10-11",channel="app")
            assert filtered["turnover"]==50 and filtered["metrics"]["checks"] is None
            app=next(x for x in filtered["channels"] if x["key"]=="app")
            assert app["checks"] is None and app["checks_coverage"]["confirmed_partial_checks"]==1
            good=await historical("2026-10-12")
            assert good["turnover"]==175 and good["metrics"]["checks"]==4
            assert {x["key"]:x["checks"] for x in good["channels"] if x["key"] in ("hall","delivery","app","kiosk")}==dict(
                hall=1,delivery=1,app=1,kiosk=1)
            good_app=await historical("2026-10-12",channel="app")
            assert good_app["turnover"]==50 and good_app["metrics"]["checks"]==1
            excel=await historical("2026-10-13")
            assert excel["turnover"]==80 and excel["metrics"]["checks"]==2
            assert next(x for x in excel["channels"] if x["key"]=="hall")["checks"]==2
            legacy=await historical("2026-10-14")
            assert legacy["turnover"]==70 and legacy["metrics"]["checks"]==7
            hall=next(x for x in legacy["channels"] if x["key"]=="hall")
            assert hall["checks"] is None and hall["checks_coverage"]["confirmed_points"]==0

        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())


def test_sales_session_revocation_and_isolation_postgres(monkeypatch):
    """Call the actual authorization wrapper using hashed sessions in PostgreSQL."""
    import hashlib

    class Request(dict):
        app = None

        def __init__(self, token=None, body=None):
            super().__init__(body=body)
            self.headers = {"Authorization": "Bearer " + token} if token else {}

        async def json(self):
            return self["body"]

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_auth_ci_" + uuid4().hex
        token = "sales-test-" + uuid4().hex
        admin_token = "admin-test-" + uuid4().hex
        expired_token = "expired-test-" + uuid4().hex
        unrelated_token = "control-test-" + uuid4().hex
        digest = lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest()
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE users (
                    user_id bigint PRIMARY KEY, full_name text,
                    is_admin boolean NOT NULL, is_super_admin boolean NOT NULL,
                    is_fired boolean NOT NULL DEFAULT false, permissions jsonb
                );
                INSERT INTO users VALUES
                    (1,'Admin',true,true,false,'{}'),
                    (2,'Manager',true,false,false,'{"sales_access":true}'),
                    (3,'Employee',false,false,false,'{"sales_access":true}');
                CREATE TABLE web_sessions (token text PRIMARY KEY, user_id bigint);
            """)
            migration = (ROOT / "database/005_sales_sessions.sql").read_text(encoding="utf-8")
            await conn.execute(migration)
            await conn.execute(migration)
            await conn.execute("INSERT INTO web_sessions VALUES ($1,1)", unrelated_token)
            await conn.execute("INSERT INTO sales_sessions(token_hash,user_id) VALUES ($1,2),($2,1)",
                               digest(token),digest(admin_token))
            await conn.execute("INSERT INTO sales_sessions(token_hash,user_id,expires_at) "
                               "VALUES ($1,2,NOW()-INTERVAL '1 second')",digest(expired_token))

            class Pool:
                @asynccontextmanager
                async def acquire(self):
                    yield conn

            monkeypatch.setattr(sales.db,"get_pool",lambda app:Pool())

            async def me(value, status=200):
                response = await sales.sales_me(Request(value))
                assert response.status == status, response.text
                return json.loads(response.text)

            assert (await me(token))["layout_scope"] == "2"
            assert (await me(admin_token))["layout_scope"] == "1"
            for denied in (None, "short", expired_token, unrelated_token, digest(token)):
                await me(denied,403)
            await conn.execute("UPDATE users SET permissions='{}' WHERE user_id=2")
            await me(token,403)
            await conn.execute("UPDATE users SET permissions='{\"sales_access\":true}',is_fired=true WHERE user_id=2")
            await me(token,403)
            await conn.execute("UPDATE users SET is_fired=false,is_admin=false WHERE user_id=2")
            await me(token,403)
            await conn.execute("UPDATE users SET is_admin=true WHERE user_id=2")
            await me(token)
            await conn.execute("ALTER TABLE users ADD COLUMN position text")
            await conn.execute("UPDATE users SET position=' Тайный гость ' WHERE user_id=2")
            await me(token,403)
            await conn.execute("UPDATE users SET position='Тайный гость' WHERE user_id=1")
            await me(admin_token,403)
            await conn.execute("UPDATE users SET position=NULL")
            await me(token)
            await me(admin_token)
            # Even a regular employee with the flag cannot use Sales.
            employee_token = "employee-test-" + uuid4().hex
            await conn.execute("INSERT INTO sales_sessions(token_hash,user_id) VALUES($1,3)",digest(employee_token))
            await me(employee_token,403)
            response = await sales.sales_logout(Request(token))
            assert response.status == 200
            await me(token,403)
            assert not await conn.fetchval("SELECT EXISTS(SELECT 1 FROM sales_sessions WHERE token_hash=$1)",digest(token))
            await me(admin_token)
            assert await conn.fetchval("SELECT COUNT(*) FROM web_sessions") == 1
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())


def test_iiko_pilot_respects_schedule_excel_and_deletion(monkeypatch):
    from dataclasses import replace
    from datetime import date, timedelta
    from decimal import Decimal
    from utils import iiko_sales, iiko_sales_worker as worker

    class Pool:
        def __init__(self, value):
            self.value = value

        @asynccontextmanager
        async def acquire(self):
            async with self.value.acquire() as conn:
                await conn.execute(f'SET search_path TO "{schema}"')
                yield conn

    schema = "sales_iiko_" + uuid4().hex

    async def scenario():
        dsn_pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
        pool = Pool(dsn_pool)
        async with dsn_pool.acquire() as conn:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
        day = date(2026, 12, 1)
        pilot = iiko_sales.Pilot("a", "Department.Id", "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1", "HourOpen", "PayTypes",
                                 "DishDiscountSumInt", "UniqOrderId", "DiscountSum")
        second = replace(pilot, restaurant_key="b", department_value="3daf2d20-59e7-48f4-a27a-8bbbfb55dcb2")
        rows = [{"sale_date": day, "quantity": 3, "total_amount": Decimal("523.72"),
                 "payment_method": "Карта", "opening_hour": 16, "check_count": 3, "reported_discount": 37.5}]
        attempts = 0

        def fetch(cfg, day):
            nonlocal attempts
            assert cfg == pilot
            attempts += 1
            return rows

        async def run(fetcher=fetch):
            return await worker.run_once(pool, pilot, day, save_records=sales._save_records,
                                         recalc_summary=sales._recalc_summary, fetch=fetcher)

        async def due(conn):
            await conn.execute("UPDATE sales_iiko_schedule SET next_attempt = NOW() - INTERVAL '1 second'")

        async def total(conn):
            return await conn.fetchval("SELECT sum(total_amount) FROM sales_records WHERE restaurant_key='a' AND sale_date=$1", day)

        try:
            async with pool.acquire() as conn:
                await conn.execute("""
                    CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text DEFAULT 'open');
                    CREATE TABLE users (user_id bigint PRIMARY KEY);
                    INSERT INTO restaurants (key,name) VALUES ('a','A'),('b','B');
                """)
                for name in ("002_create_sales_tables.sql", "036_sales_iiko_pilot.sql",
                             "037_restaurant_integrations.sql", "039_sales_iiko_card_profiles.sql",
                             "040_sales_iiko_unknown_metrics.sql"):
                    sql = (ROOT / "database" / name).read_text(encoding="utf-8")
                    await conn.execute(sql)
                    await conn.execute(sql)
            assert await run() == "not_due"
            assert attempts == 0
            reference_day = day - timedelta(days=1)
            async with pool.acquire() as conn:
                reference_import = await conn.fetchval("""
                    INSERT INTO sales_imports (restaurant_key,filename,file_path,status)
                    VALUES ('a','baseline.xlsx','test','completed') RETURNING id
                    """)
                await sales._save_records(conn, reference_import, "a", [rows[0] | {"sale_date": reference_day}])

            class FixedClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime(2026, 12, 1, 16, tzinfo=tz)

            class PreviewRequest(dict):
                app = None

                async def json(self):
                    return {"day": reference_day.isoformat(), "restaurant_key": self.get("restaurant_key", "a")}

            async def admin(request):
                return {"is_super_admin": request["is_super_admin"]}

            monkeypatch.setattr(sales, "datetime", FixedClock)
            monkeypatch.setattr(sales, "_sales_user", admin)
            monkeypatch.setattr(sales.db, "get_pool", lambda app: pool)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            monkeypatch.setattr(sales, "_iiko_check_running", False)
            monkeypatch.delenv(iiko_sales.PRESET_ENV, raising=False)
            monkeypatch.setenv(iiko_sales.MAPPINGS_ENV, json.dumps([pilot.__dict__, second.__dict__]))
            monkeypatch.setattr(iiko_sales, "fetch_snapshot", lambda cfg, day: [rows[0] | {"total_amount": Decimal("513.72")}])
            assert (await sales.sales_iiko_preview(PreviewRequest(is_super_admin=False))).status == 403
            incorrect = await sales.sales_iiko_preview(PreviewRequest(is_super_admin=True))
            assert incorrect.status == 200 and json.loads(incorrect.text)["matches"] is False
            assert await run() == "not_due"
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            monkeypatch.setattr(iiko_sales, "fetch_snapshot", lambda cfg, day: [rows[0] | {"sale_date": day}])
            other = await sales.sales_iiko_preview(PreviewRequest(is_super_admin=True, restaurant_key="b"))
            assert other.status == 409  # point a's Excel cannot verify point b
            preview = await sales.sales_iiko_preview(PreviewRequest(is_super_admin=True))
            assert preview.status == 200 and json.loads(preview.text)["matches"] is True
            assert sorted(await asyncio.gather(run(), run())) == ["imported", "not_due"]
            assert attempts == 1
            assert await worker.run_once(pool, second, day, save_records=sales._save_records,
                                         recalc_summary=sales._recalc_summary, fetch=fetch) == "not_due"
            async with pool.acquire() as conn:
                assert await conn.fetchval("SELECT count(*) FROM sales_iiko_verified WHERE restaurant_key='b'") == 0
                assert await total(conn) == Decimal("523.72")
                interval = await conn.fetchval("SELECT next_attempt-NOW() FROM sales_iiko_schedule")
                assert 590 < interval.total_seconds() <= 600
                await due(conn)
            assert await run() == "unchanged"
            async with pool.acquire() as conn:
                await due(conn)
            assert await run(lambda p, d: []) == "empty"
            async with pool.acquire() as conn:
                assert await total(conn) == Decimal("523.72")
                await due(conn)
            rows[0]["total_amount"] = Decimal("721.37")
            assert await run() == "imported"
            async with pool.acquire() as conn:
                assert await conn.fetchval("SELECT count(*) FROM sales_imports WHERE filename='Автоимпорт iikoCloud'") == 1
                assert await total(conn) == Decimal("721.37")
                await conn.execute("DELETE FROM sales_records WHERE restaurant_key='a' AND sale_date=$1", day)
                manual = await conn.fetchval("""INSERT INTO sales_imports (restaurant_key,filename,file_path,status)
                       VALUES ('a','report.xlsx','test','completed') RETURNING id""")
                await sales._save_records(conn, manual, "a", [rows[0] | {"total_amount": Decimal("112.34")}])
                await due(conn)
            assert await run() == "excel"
            async with pool.acquire() as conn:
                assert await total(conn) == Decimal("112.34")
                await conn.execute("DELETE FROM sales_imports WHERE filename='Автоимпорт iikoCloud'")
                await conn.execute("DELETE FROM sales_imports WHERE filename='report.xlsx'")
                await due(conn)
            assert await run() == "deleted"
            async with pool.acquire() as conn:
                assert await total(conn) is None
                await conn.execute("UPDATE restaurants SET force_status='closed' WHERE key='a'")
                await due(conn)
            assert await run() == "not_due"
        finally:
            async with dsn_pool.acquire() as conn:
                await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await dsn_pool.close()

    asyncio.run(scenario())


def test_restaurant_integrations_persist_separately_and_prevent_duplicate_iiko_codes(monkeypatch):
    from contextlib import contextmanager

    import psycopg2
    from psycopg2 import errors, sql

    from routes import core

    schema = "restaurant_int_" + uuid4().hex
    migration = (ROOT / "database" / "037_restaurant_integrations.sql").read_text(encoding="utf-8")

    @contextmanager
    def scope():
        conn = psycopg2.connect(DSN)
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
                yield conn
        finally:
            conn.close()

    setup = psycopg2.connect(DSN)
    try:
        with setup:
            with setup.cursor() as cur:
                cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        monkeypatch.setattr(core, "get_conn", scope)
        with scope() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text);
                    CREATE TABLE admin_audit (admin_id bigint, action text, target_type text, target_id text, details text);
                    INSERT INTO restaurants VALUES ('a','Беляево','open'),('b','Вернадка','open'),
                        ('office','Офис','open'),('closed','Закрытая точка','closed'),('unmapped','Без настройки','open');
                """)
                cur.execute(migration)
                cur.execute(migration)
        load = core._sync_restaurant_integrations
        assert load("office", "read", (), 1) is None
        assert load("a", "read", (), 1) == {}
        load("a", "save_iiko", ("Беляево", "БЛ"), 1)
        load("a", "save_email", ("branch@example.test",), 1)
        assert load("a", "check_iiko", (), 1) == {"iiko_name": "Беляево", "iiko_code": "БЛ"}
        assert load("b", "read", (), 1) == {}
        with pytest.raises(errors.UniqueViolation) as duplicate:
            load("b", "save_iiko", ("Вернадка", "бл"), 1)
        assert duplicate.value.diag.constraint_name == "restaurant_integrations_iiko_code_unique"
        assert load("a", "save_iiko", (None, None), 1) == {
            "iiko_name": None, "iiko_code": None, "restaurant_email": "branch@example.test",
        }
        load("b", "save_iiko", ("Вернадка", "бл"), 1)
        load("closed", "save_iiko", ("Закрытая точка", "ЗК"), 1)
        with scope() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM restaurants WHERE key='a'")
                assert cur.fetchone() == ("a", "Беляево", "open")
                cur.execute(sales.ACTIVE_CARD_RESTAURANTS + " ORDER BY r.key")
                assert cur.fetchall() == [("b", "Вернадка", "Вернадка", "бл")]
                cur.execute("SELECT details FROM admin_audit")
                assert {row[0] for row in cur.fetchall()} == {"fields=iiko_name,iiko_code", "fields=restaurant_email"}
    finally:
        with setup:
            with setup.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        setup.close()


def test_private_telegram_demo_requires_superadmin_and_opt_in(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import sales_telegram_demo
    from scripts import sales_telegram_demo as formatting

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_ci_" + uuid4().hex
        requests = []
        updates = []

        class FakeTelegram:
            def __init__(self, _token):
                pass

            def verify(self):
                pass

            def call(self, method, **body):
                requests.append((method, body))
                if method == "getUpdates":
                    assert body == {"timeout": 0, "limit": 100}
                    return list(updates)
                assert method == "sendMessage"
                assert body["chat_id"] == 451
                assert "Москва Сити — <b>16 шт.</b> ✅" in body["text"]
                assert "Полное название тестового ресторана —" in body["text"]
                assert "Офис" not in body["text"] and "Закрытая точка" not in body["text"]
                return {"chat": {"type": "private", "id": 451}, "message_id": 81}

        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        async def auth(request):
            return {
                "sales-user": {"user_id": 3, "is_super_admin": False},
                "owner": {"user_id": 4, "is_super_admin": True},
                "other-owner": {"user_id": 5, "is_super_admin": True},
            }.get(request.headers.get("Authorization"))

        def update(nonce, kind, receiver):
            return {"message": {"text": f"/start {nonce}", "date": int(sales_telegram_demo.time.time()),
                                "chat": {"type": kind, "id": receiver}, "from": {"id": 451, "is_bot": False}}}

        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text);
                INSERT INTO restaurants VALUES ('city','Сити',NULL),
                    ('test','Полное название тестового ресторана','open'),
                    ('office','Офис','open'),('closed','Закрытая точка','closed')
            """)
            sql = (ROOT / "database" / "047_sales_telegram_demo.sql").read_text()
            await conn.execute(sql)
            await conn.execute(sql)
            monkeypatch.setattr(sales, "_sales_user", auth)
            monkeypatch.setattr(sales_telegram_demo.db, "get_pool", lambda _app: Pool())
            monkeypatch.setattr(formatting, "Telegram", FakeTelegram)
            app = web.Application()
            app.router.add_post("/api/sales/settings/telegram-demo", sales.sales_telegram_private_preview)
            async with TestClient(TestServer(app)) as client:
                async def post(user, action, expected):
                    response = await client.post("/api/sales/settings/telegram-demo",
                                                 headers={"Authorization": user}, json={"action": action})
                    data = await response.json()
                    assert response.status == expected, data
                    return data

                await post("", "prepare", 403)
                await post("sales-user", "prepare", 403)
                assert not requests
                first = await post("owner", "prepare", 200)
                nonce = first["url"].split("=", 1)[-1]
                assert await post("owner", "prepare", 200) == first
                updates.extend([update(nonce, "supergroup", -451), update("different", "private", 451)])
                await post("owner", "send", 409)
                await post("other-owner", "send", 409)
                updates.append(update(nonce, "private", 451))
                await post("owner", "send", 200)
                await post("owner", "send", 409)
                await post("owner", "prepare", 409)
                assert len([1 for method, _ in requests if method == "sendMessage"]) == 1
        finally:
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())


def test_telegram_schedule_separates_save_test_enable_and_sends_once(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from datetime import datetime
    from utils import sales_telegram_schedule as schedule

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_ci_" + uuid4().hex
        sent = []

        class Pool:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        class Bot:
            def call(self, method, **body):
                if method == "getMe":
                    return {"id": 13, "username": "Wok_kerbot"}
                if method == "getChat":
                    assert body["chat_id"] == -10012345678
                    return {"type": "supergroup", "is_forum": True, "id": -10012345678, "title": "Синтетика"}
                if method == "getChatMember":
                    return {"status": "member"}
                assert method == "sendMessage" and body["message_thread_id"] == 3
                assert body["chat_id"] == -10012345678
                sent.append(body["text"])
                return {"chat": {"type": "supergroup", "id": -10012345678},
                        "message_thread_id": 3, "message_id": len(sent)}

        async def auth(request):
            return {"owner": {"user_id": 4, "is_super_admin": True},
                    "reader": {"user_id": 9, "is_super_admin": False}}.get(request.headers.get("Authorization"))

        path = "/api/sales/settings/telegram-schedule"
        headers = {"Authorization": "owner"}
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE users(user_id bigint PRIMARY KEY, full_name text, position text, is_fired boolean);
                CREATE TABLE restaurants(key text PRIMARY KEY, name text, force_status text, territory_manager_id bigint);
                CREATE TABLE restaurant_integrations(restaurant_key text, iiko_name text, iiko_code text);
                CREATE TABLE sales_order_type_settings(id integer, mapping jsonb);
                INSERT INTO sales_order_type_settings VALUES (1,'{"Касса":"Зал"}');
                INSERT INTO users VALUES (5,'Тестовая территория','ТУ',FALSE);
                INSERT INTO users VALUES (6,'Другая территория','ТУ',FALSE);
                INSERT INTO restaurants VALUES ('a','Синтетический ресторан','open',5),
                     ('b','Другая территория','open',6), ('office','Офис','open',5),
                     ('gone','Закрытая точка','closed',5), ('no-data','Пустая точка','open',5);
                INSERT INTO restaurant_integrations VALUES ('a','Ресторан А','А'), ('b','Ресторан Б','Б');
            """)
            migration = (ROOT / "database" / "048_sales_telegram_schedule.sql").read_text()
            for filename in ("044_sales_rating_goals.sql", "045_sales_rating_products.sql", "046_sales_rating_facts.sql", "051_sales_rating_attempt.sql"):
                await conn.execute((ROOT / "database" / filename).read_text())
            await conn.execute(migration)
            await conn.execute(migration)
            await conn.execute("INSERT INTO sales_rating_goal_versions (effective_from,topping,updated_by) VALUES ('2026-12-06',15,4)")
            await conn.execute("INSERT INTO sales_rating_product_settings (category,product_ids,updated_by) VALUES ('topping',ARRAY[$1::uuid],4)", uuid4())
            mapping, groups = await schedule.facts.configuration(conn)
            at = datetime(2026, 12, 6, 11, 55, tzinfo=schedule.CLOCK)
            for key, name, code, qty in (("a", "Ресторан А", "А", 14), ("b", "Ресторан Б", "Б", 101)):
                version = schedule.facts.fingerprint({"iiko_name": name,"iiko_code": code}, mapping, groups)
                await conn.execute(
                    "INSERT INTO sales_rating_daily_facts(restaurant_key,sale_date,fingerprint,quantities,checked_at) VALUES($1,$2,$3,$4::jsonb,$5)",
                    key, at.date(), version, '{"topping":%d}' % qty, at)

            monkeypatch.setattr(sales, "_sales_user", auth)
            monkeypatch.setattr(sales.db, "get_pool", lambda _app: Pool())
            monkeypatch.setattr(schedule, "api", Bot)
            app = web.Application()
            app.router.add_get(path, sales.telegram_schedule_settings)
            app.router.add_post(path, sales.telegram_schedule_settings)
            async with TestClient(TestServer(app)) as client:
                async def post(action, wanted, revision=None, **extra):
                    r = await client.post(path, headers=headers,
                        json={"action": action, "territory_id": "5", "revision": revision, **extra})
                    assert r.status == wanted, await r.text()

                assert (await client.get(path, headers={"Authorization": "reader"})).status == 403
                await post("save", 200, link="https://t.me/c/12345678/3/88", slots=["12:00"])
                assert not sent
                r = await client.get(path, headers=headers)
                rows = {r["user_id"]: r for r in (await r.json())["territories"]}
                assert rows["6"]["revision"] is None
                row = rows["5"]
                revision = row["revision"]
                assert row["enabled"] is False
                await post("enable", 409, revision)
                await post("test", 200, revision)
                assert len(sent) == 1 and "Рабочих данных нет" in sent[0]
                await post("test", 409, revision)
                await post("enable", 200, revision)
                now = datetime(2026, 12, 6, 12, 0, 10, tzinfo=schedule.CLOCK)
                await conn.execute("UPDATE sales_telegram_schedules SET enabled_at=$1", now.replace(hour=11))
                await schedule.tick(Pool(), now)
                await schedule.tick(Pool(), now)
                assert len(sent) == 2
                assert "✅ Синтетический ресторан — <b>14</b>" in sent[1]
                assert "🆘 Пустая точка — <b>Нет данных</b>" in sent[1]
                assert not any(name in sent[1] for name in ("Другая территория", "Закрытая точка", "Офис", "— <b>101</b>"))
                assert await conn.fetchval("SELECT state FROM sales_telegram_dispatches") == "sent"
                await conn.execute("""
                    UPDATE sales_rating_daily_facts SET quantities='{"topping":{"confirmed_quantity":16}}'
                    WHERE restaurant_key='a'
                """)
                partial = await schedule.report(conn, 5, now, now)
                assert "⚠️ Синтетический ресторан — <b>16*</b>" in partial
                assert "Неполные данные" in partial and "✅ Синтетический ресторан" not in partial
                await conn.execute("UPDATE sales_rating_daily_facts SET last_attempt_at=$1 WHERE restaurant_key='a'", now)
                stale = await schedule.report(conn, 5, now, now)
                assert "🆘 Синтетический ресторан — <b>Нет данных</b>" in stale
                # Simulate downtime spanning two slots, then restart later the same day.
                await conn.execute("""
                    UPDATE sales_telegram_schedules SET slots=ARRAY['12:00','13:00','14:00','15:00']
                """)
                caught_up = now.replace(hour=14, minute=31)
                await conn.execute("""
                    UPDATE sales_rating_daily_facts SET checked_at=$1, quantities='{"topping":16}'
                    WHERE restaurant_key='a'
                """, caught_up.replace(minute=28))
                real_api = schedule.api

                class FailedPreflight(Bot):
                    def call(self, method, **body):
                        assert method == "getMe"  # No sendMessage was reached.
                        raise TimeoutError

                retries = {}
                monkeypatch.setattr(schedule, "api", FailedPreflight)
                await schedule.tick(Pool(), caught_up, retries)
                assert len(sent) == 2
                assert await conn.fetchval("SELECT count(*) FROM sales_telegram_dispatches") == 1
                monkeypatch.setattr(schedule, "api", real_api)
                await schedule.tick(Pool(), caught_up, retries)
                assert len(sent) == 2  # A preflight failure backs off for one minute.
                await schedule.tick(Pool(), caught_up, {})  # A restarted worker can recover immediately.
                await schedule.tick(Pool(), caught_up)
                assert len(sent) == 3
                assert "6 декабря · сводка на 14:00 МСК" in sent[2]
                assert "14:31" not in sent[2] and "Данные по точкам" not in sent[2]
                assert "✅ Синтетический ресторан — <b>16</b>" in sent[2]
                assert [r["scheduled_at"].astimezone(schedule.CLOCK).hour for r in await conn.fetch(
                    "SELECT scheduled_at FROM sales_telegram_dispatches ORDER BY scheduled_at"
                )] == [12, 14]
                # An attempted send with unknown outcome must never be repeated.
                await conn.execute("""
                    INSERT INTO sales_telegram_dispatches VALUES(-10012345678,3,$1,5,'attempted')
                """, now.replace(hour=15, second=0))
                await schedule.tick(Pool(), now.replace(hour=16))
                await schedule.tick(Pool(), now.replace(day=7, hour=1))
                assert len(sent) == 3
                await post("disable", 200, revision)
                assert not await conn.fetchval("SELECT enabled FROM sales_telegram_schedules")
        finally:
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())


def test_today_pace_uses_the_same_minute_but_separate_basis_per_channel(monkeypatch):
    from datetime import timedelta
    from decimal import Decimal
    from utils import iiko_sales_worker
    from utils.sales_hourly_plan import reference_dates

    tz = ZoneInfo("Europe/Moscow")
    now = datetime(2026, 12, 8, 14, 37, tzinfo=tz)
    observed = now.replace(minute=31)
    day = now.date()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    class Request(dict):
        app = None

        async def json(self):
            return self["body"]

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_pace_" + uuid4().hex
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL, force_status text DEFAULT 'open');
                CREATE TABLE users (user_id bigint PRIMARY KEY);
                INSERT INTO users(user_id) VALUES (1);
                INSERT INTO restaurants(key,name,force_status) VALUES ('a','A','open'),('b','B','open'),('off','Closed','closed');
            """)
            for filename in ("002_create_sales_tables.sql", "004_sales_order_type_settings.sql",
                             "023_sales_daily_plans.sql", "036_sales_iiko_pilot.sql", "040_sales_iiko_unknown_metrics.sql",
                             "041_sales_hall_plans.sql",
                             "049_sales_plan_hall_methods.sql"):
                await conn.execute((ROOT / "database" / filename).read_text())
            await conn.execute("""
                INSERT INTO sales_order_type_settings (id,mapping,hall_methods)
                VALUES (1,'{}','["cash","app"]');
                INSERT INTO sales_hall_daily_plans (restaurant_key,plan_date,amount,updated_by)
                VALUES ('a','2026-12-08',500000,1),('b','2026-12-08',500000,1);
                INSERT INTO sales_daily_plans (restaurant_key,plan_date,amount,updated_by)
                VALUES ('a','2026-12-08',600000,1);
            """)

            def bucket(hour, method, amount):
                return {"opening_hour": hour, "payment_method": method, "total_amount": Decimal(amount)}

            async def save(key, d, values, stamp):
                return await iiko_sales_worker._store_snapshot(
                    conn, key, d, values, sales._save_records, observed_at=stamp
                )

            refs = reference_dates(day)
            for ref in refs[:2]:
                stamp = datetime.combine(ref+timedelta(days=1), now.timetz())
                await save("a", ref, [bucket(13,"cash",100),bucket(14,"app",100),
                                      bucket(13,"delivery",200)], stamp)
            await save("a", refs[2], [bucket(13,"cash",10000)],
                       datetime.combine(refs[2], now.timetz()))
            live = [bucket(13,"cash",200000),bucket(14,"app",180000),
                    bucket(13,"delivery",90000), bucket(22,"cash",0), bucket(23,"delivery",0)]
            assert await save("a", day, live, observed) == "imported"
            await save("off", day, live, observed)
            await save("b", day, [bucket(14,"delivery",35000)], observed)

            class Pool:
                @asynccontextmanager
                async def acquire(self):
                    yield conn

            async def scoped(request, **kwargs):
                return ["a", "b", "off"]

            monkeypatch.setattr(sales.db, "get_pool", lambda app: Pool())
            monkeypatch.setattr(sales, "_sales_restaurant_scope", scoped)
            monkeypatch.setattr(sales, "datetime", Clock)

            async def get(**changes):
                request = Request(admin={"user_id": 1}, body={
                    "date_from": str(day), "date_to": str(day), "channel": "hall", **changes})
                response = await sales.sales_plans.__wrapped__(request)
                return response.status, json.loads(response.text).get("data")

            status, data = await get()
            assert status == 200 and data["intraday"]
            rows = {r["key"]: r for r in data["restaurants"]}
            assert set(rows) == {"a", "b"}
            assert rows["a"]["plan"] == 500000
            pace = rows["a"]["pace"]
            assert pace["actual"] == 380000
            assert pace["as_of"] == "14:31"
            assert pace["plan_to_now"] == 379166.66
            assert pace["history_days"] == 2 and sum(pace["hourly_plan"]) == 500000
            assert rows["b"]["actual"] == 0 and rows["b"]["actual_days"] == 1
            assert rows["b"]["pace"]["actual"] == 0
            assert rows["b"]["pace"]["plan_to_now"] is None
            _, data = await get(channel="all")
            assert data["intraday"] and data["pace_ready"]
            full = data["restaurants"][0]
            assert full["plan"] == 600000 and full["pace"]["as_of"] == "14:31"
            assert full["pace"]["actual"] == 470000 and full["pace"]["plan_to_now"] == 527500
            assert sum(full["pace"]["hourly_plan"]) == 600000
            diagnostic = await sales._sales_iiko_snapshot_summary(conn, "a", day, ["cash","app"])
            assert diagnostic["has_snapshot"] and diagnostic["status"] == "completed"
            assert diagnostic["stamp"] == observed and diagnostic["all_future"] is None
            # Two real future payments must not pass merely because they net to zero.
            assert await save("a", day, live + [bucket(22,"app",25), bucket(22,"refund",-25)], observed) == "imported"
            _, data = await get(channel="all")
            assert data["restaurants"][0]["pace"]["as_of"] is None
            _, data = await get()
            assert data["restaurants"][0]["pace"]["as_of"] is None

            diagnostic = await sales._sales_iiko_snapshot_summary(conn, "a", day, ["cash","app"])
            assert diagnostic["all_future"] == diagnostic["hall_future"] == [22]

            # Zero amounts are safe only with a known hour.
            assert await save("a", day, live + [bucket(None,"cash",0)], observed) == "imported"
            _, data = await get(channel="all")
            assert data["restaurants"][0]["pace"]["as_of"] is None

            diagnostic = await sales._sales_iiko_snapshot_summary(conn, "a", day, ["cash","app"])
            assert diagnostic["all_missing"] == diagnostic["hall_missing"] == 1
            assert diagnostic["all_future"] is None
            assert not (await sales._sales_iiko_snapshot_summary(conn, "a", day - timedelta(days=1), ["cash"]))["has_snapshot"]
            assert await save("a", day, live, observed) == "imported"
            await conn.execute("UPDATE sales_order_type_settings SET hall_methods='[]'")
            _, data = await get()
            assert not data["pace_ready"] and data["restaurants"][0]["pace"] is None
            _, data = await get(channel="all")
            assert data["pace_ready"] and data["restaurants"][0]["pace"]["actual"] == 470000
            await conn.execute("""UPDATE sales_order_type_settings SET hall_methods='["cash","app"]'""")
            assert await save("a", day, live, now) == "unchanged"
            _, data = await get()
            assert data["restaurants"][0]["pace"]["as_of"] == "14:37"
            assert (await get(restaurant_keys=["secret"]))[0] == 403
            _, data = await get(date_from=str(refs[0]), date_to=str(refs[0]))
            assert not data["intraday"]

            async def replace_with_excel(ref, *, wrong_day=False):
                # Match what the standard import does when it replaces a point/day.
                await conn.execute("DELETE FROM sales_records WHERE restaurant_key='a' AND sale_date=$1",ref)
                stamp = datetime.combine(ref + timedelta(days=0 if wrong_day else 1), now.timetz())
                import_id = await conn.fetchval("""
                    INSERT INTO sales_imports(restaurant_key,filename,file_path,status,processed_at)
                    VALUES('a','iiko-daily.xlsx','test-only','completed',$1) RETURNING id
                """, stamp)
                await sales._save_records(conn, import_id, "a", [
                    dict(bucket(13,"cash",100),sale_date=ref,source_restaurant="A"),
                    dict(bucket(14,"app",100),sale_date=ref,source_restaurant="A"),
                    dict(bucket(13,"delivery",200),sale_date=ref,source_restaurant="A"),
                ])
                return import_id

            await replace_with_excel(refs[0])
            await replace_with_excel(refs[1],wrong_day=True)
            _, data = await get()
            pace = data["restaurants"][0]["pace"]
            assert pace["history_days"] == pace["history_excel_days"] == 1
            assert pace["plan_to_now"] is None

            import_id = await replace_with_excel(refs[1])
            _, data = await get()
            pace = data["restaurants"][0]["pace"]
            assert pace["history_days"] == pace["history_excel_days"] == 2
            assert pace["actual"] == 380000 and pace["as_of"] == "14:37"
            assert pace["plan_to_now"] == 404166.66
            _, data = await get(channel="all")
            assert data["restaurants"][0]["pace"]["plan_to_now"] == 542500

            await sales._save_records(conn,import_id,"a",[
                dict(bucket(13,"cash",100),sale_date=refs[1],source_restaurant="A")
            ])
            _, data = await get()
            assert data["restaurants"][0]["pace"]["history_days"] == 1
            assert data["restaurants"][0]["pace"]["plan_to_now"] is None

        finally:
            await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
            await conn.close()

    asyncio.run(scenario())


def test_order_evidence_reads_only_owned_point_day_in_postgres(monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from datetime import date

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 23, 12, tzinfo=tz)

    class Request(dict):
        app = None
        async def json(self):
            return self["body"]

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_order_evidence_" + uuid4().hex
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text, force_status text);
                CREATE TABLE restaurant_integrations (restaurant_key text, iiko_name text, iiko_code text);
                CREATE TABLE sales_order_type_settings (id int, mapping jsonb);
                CREATE TABLE sales_imports (id bigint PRIMARY KEY, status text);
                CREATE TABLE sales_records (import_id bigint, restaurant_key text, sale_date date,
                    payment_method text, quantity int, total_amount numeric, extra_data jsonb);
                CREATE TABLE sales_iiko_snapshots (restaurant_key text, sale_date date, import_id bigint);
                CREATE TABLE sales_iiko_schedule (state text, next_attempt timestamptz);
                INSERT INTO restaurants VALUES ('a','Тест A','open'),('b','Тест B','open');
                INSERT INTO restaurant_integrations VALUES ('a','Тест A','01'),('b','Тест B','02');
                INSERT INTO sales_order_type_settings VALUES (1,'{"Cash":"Зал","App":"Доставка"}');
                INSERT INTO sales_imports VALUES (1,'completed'),(2,'completed');
                INSERT INTO sales_iiko_snapshots VALUES ('a','2026-12-22',1),('b','2026-12-22',2);
                INSERT INTO sales_records VALUES
                    (1,'a','2026-12-22','Cash',NULL,40,'{"opening_hour":10,"iiko_hour_checks_contribution":3,"check_count":2}'),
                    (1,'a','2026-12-22','App',NULL,60,'{"opening_hour":10,"iiko_hour_checks_contribution":0}'),
                    (2,'b','2026-12-22','Cash',NULL,999,'{"opening_hour":10,"iiko_hour_checks_contribution":99}'),
                    (1,'a','2026-12-21','Cash',NULL,999,'{"opening_hour":10,"iiko_hour_checks_contribution":99}');
            """)
            class Pool:
                @asynccontextmanager
                async def acquire(self):
                    yield conn
            monkeypatch.setattr(sales.db, "get_pool", lambda app: Pool())
            monkeypatch.setattr(sales, "datetime", Clock)
            monkeypatch.setattr(sales, "_sales_user", AsyncMock(return_value={"is_super_admin":True}))
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            monkeypatch.setattr(sales, "_iiko_check_running", False)
            probe = Mock(return_value={"state":"order_totals_mismatch"})
            monkeypatch.setattr(sales.iiko_sales_order_evidence, "preview", probe)
            async def call():
                response = await sales.sales_iiko_source_preview(Request(body={
                    "restaurant_key":"a","day":"2026-12-22","receipt_order_evidence":True}))
                assert response.status == 200, response.text
                return probe.call_args.args
            a = await call()
            assert a[:4] == ("Тест A","01",date(2026,12,22),{"Cash":"Зал","App":"Доставка"})
            rows = {r["payment_method"]:dict(r) for r in a[4]}
            assert set(rows) == {"Cash","App"}
            assert rows["Cash"]["total_checks"] == 3 and rows["Cash"]["payment_checks"] == 2
            assert rows["App"]["total_checks"] == 0 and rows["App"]["payment_checks"] is None
            assert await conn.fetchval("SELECT COUNT(*) FROM sales_records") == 4
            expected={(10,"Cash"):{"total_amount":40},(10,"App"):{"total_amount":60}}
            baseline={10:(100,3)}
            compare=sales.iiko_sales_order_evidence._stored_comparison
            # Explicit check_count must not stand in for absent independent data;
            # even a legacy quantity from an iiko-owned row is not payment proof.
            await conn.execute("""
                UPDATE sales_records SET extra_data='{"opening_hour":10,"check_count":3}'
                WHERE restaurant_key='a' AND sale_date='2026-12-22' AND payment_method='Cash';
                UPDATE sales_records SET quantity=0,
                    extra_data='{"opening_hour":10,"iiko_hour_checks_contribution":0,"source_restaurant":"legacy"}'
                WHERE restaurant_key='a' AND sale_date='2026-12-22' AND payment_method='App';
            """)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            missing = (await call())[4]
            groups={r["payment_method"]:dict(r) for r in missing}
            assert groups["Cash"]["total_check_rows"] == 0 and groups["Cash"]["total_checks"] is None
            assert groups["App"]["payment_check_rows"] == 0 and groups["App"]["payment_checks"] is None
            assert compare(missing,expected,baseline) == {"state":"saved_baseline_mismatch"}
            await conn.execute("""
                UPDATE sales_records SET extra_data='{"opening_hour":10,"iiko_hour_checks_contribution":3,"check_count":3}'
                WHERE restaurant_key='a' AND sale_date='2026-12-22' AND payment_method='Cash';
            """)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            assert compare((await call())[4],expected,baseline) == dict(
                state="compared",covered_hours=0,observed_hours=1,confirmed_checks=0)
            # True explicit payment zero can certify a complete independent hour.
            await conn.execute("""
                UPDATE sales_records SET extra_data='{"opening_hour":10,"iiko_hour_checks_contribution":0,"check_count":0}'
                WHERE restaurant_key='a' AND sale_date='2026-12-22' AND payment_method='App';
            """)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            assert compare((await call())[4],expected,baseline) == dict(
                state="compared",covered_hours=1,observed_hours=1,confirmed_checks=3)
            # A duplicate row whose amount/count contribution is zero keeps all
            # grouped totals identical, but cannot certify the saved snapshot.
            await conn.execute("""
                INSERT INTO sales_records VALUES
                (1,'a','2026-12-22','Cash',123,0,
                 '{"opening_hour":10,"iiko_hour_checks_contribution":0,"check_count":0}');
            """)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            assert compare((await call())[4],expected,baseline) == {"state":"saved_baseline_mismatch"}
            await conn.execute("DELETE FROM sales_records WHERE quantity=123")
            # A foreign row on the exact point/day blocks snapshot comparison;
            # it is never silently included, overwritten or removed.
            await conn.execute("""
                INSERT INTO sales_records VALUES
                (2,'a','2026-12-22','Cash',NULL,10,'{"opening_hour":10}')
            """)
            monkeypatch.setattr(sales, "_iiko_next_check", 0)
            assert not (await call())[4]
            assert await conn.fetchval("SELECT COUNT(*) FROM sales_records") == 5
        finally:
            await conn.execute("RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("days,hours,warm_runs", [(42,12,7),(367,4,5)])
def test_bounded_sales_executive_compact_benchmark_and_parity(monkeypatch, capsys, days, hours, warm_runs):
    """Diagnostic, not a latency gate. Compact SQL vs exact #802 reference.
    
    Only existing disposable Sales PG16 CI. No external source or installed
    database: 14 points x 42 days x 12 or 367 days x 4 hours x 4 payment rows.
    The 367-day case is date-range stress, not full-density yearly traffic.
    Complete and incomplete fixtures must give equivalent #802 results;
    separate differential cases below cover the uncertainty contract.
    """
    import math
    import statistics
    import time
    from datetime import date, timedelta
    from urllib.parse import urlsplit
    
    parsed = urlsplit(DSN)
    if (parsed.scheme != "postgresql" or parsed.hostname != "127.0.0.1"
            or parsed.path != "/sales_test" or parsed.query or parsed.fragment):
        pytest.skip("benchmark is confined to the existing disposable Sales CI database")
    end = date(2026, 10, 13) if days == 42 else date(2026, 12, 28)
    start = end - timedelta(days=days)
    keys = [f"synthetic-perf-{i:02}" for i in range(14)]
    mapping = {"Cash": "Зал", "Delivery": "Доставка", "App": "Приложение", "Kiosk": "Киоск"}
    row_count = 14 * days * hours * 4

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime(2026, 12, 28, 16, 0, tzinfo=ZoneInfo("Europe/Moscow"))
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    class Request(dict):
        app = None
        async def json(self):
            return self["body"]

    # Verbatim #802 full-hour executive projection. It is an isolated
    # reference only; the candidate handler uses the compact query.
    def reference_sql(where, channel):
        total = sales.ALL_CHECKS if not channel else sales.PAYMENT_CHECKS
        discounts = "(sr.extra_data::jsonb->>'reported_discount')::numeric"
        if not channel:
            discounts = f"COALESCE({discounts}, (sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric)"
        return f"""
                SELECT sr.restaurant_key, sr.payment_method, sr.sale_date AS day,
                       CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                            THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
                       COUNT(*) AS row_count, SUM(sr.total_amount) AS sales,
                       COUNT({total}) AS check_rows, SUM({total}) AS checks,
                       COUNT({discounts}) AS discount_rows, SUM({discounts}) AS discounts,
                       COUNT({sales.PAYMENT_CHECKS}) AS payment_check_rows, SUM({sales.PAYMENT_CHECKS}) AS payment_checks,
                       COUNT(*) FILTER (WHERE snap.import_id IS NOT NULL OR
                           sr.extra_data::jsonb ? 'iiko_hour_checks_contribution') AS iiko_rows,
                       COUNT({sales.IIKO_HOUR_CHECKS}) AS independent_rows,
                       SUM({sales.IIKO_HOUR_CHECKS}) AS independent_checks,
                       BOOL_OR(sr.total_amount <> 0 OR COALESCE({sales.PAYMENT_CHECKS}, 0) > 0) AS payment_activity
                FROM sales_records sr LEFT JOIN sales_iiko_snapshots snap
                  ON snap.restaurant_key=sr.restaurant_key AND snap.sale_date=sr.sale_date AND snap.import_id=sr.import_id
                {where} GROUP BY 1, 2, 3, 4
            """

    def reference_metrics(rows, methods, other=False):
        whole=sales.reconcile_stored_channel_groups(rows)
        incomplete=sales._incomplete_iiko_points(whole)
        selected=whole if methods is None else sales.reconcile_stored_channel_groups(rows,methods,other=other)
        return (sales._executive_restaurant_metrics(selected,mapping,incomplete_points=incomplete,
                                                   channel_filtered=methods is not None),incomplete)

    def compact_metrics(rows, methods):
        from utils.sales_executive_compact import executive_compact_rows
        selected,incomplete=executive_compact_rows(rows)
        return (sales._executive_restaurant_metrics(selected,mapping,incomplete_points=incomplete,
                                                   channel_filtered=methods is not None),incomplete)

    def assert_parity(reference,compact):
        a,ai=reference
        b,bi=compact
        assert ai==bi and a.keys()==b.keys()
        for key in a:
            assert a[key].keys()==b[key].keys()
            for field,value in a[key].items():
                actual=b[key][field]
                # Compact sums preserve Decimal until the existing presentation
                # helper; sub-cent floating accumulation order is not data loss.
                if type(value) is float and "checks" not in field:
                    assert actual==pytest.approx(value,rel=1e-12,abs=1e-8), (key,field)
                else:
                    assert actual==value,(key,field)

    def timing(values):
        ordered = sorted(values)
        return {"median_ms": round(statistics.median(ordered), 2),
                "p95_nearest_rank_ms": round(ordered[math.ceil(.95 * len(ordered)) - 1], 2)}

    def plan_summary(document):
        top = document[0]
        root = top["Plan"]
        nodes = []
        record_scan_rows = 0
        record_filter_rows = 0
        def visit(node):
            nonlocal record_scan_rows, record_filter_rows
            nodes.append(node["Node Type"])
            if node.get("Relation Name") == "sales_records":
                loops = node.get("Actual Loops", 0)
                record_scan_rows += node.get("Actual Rows", 0) * loops
                record_filter_rows += node.get("Rows Removed by Filter", 0) * loops
            for child in node.get("Plans", []):
                visit(child)
        visit(root)
        return {"node_types": nodes, "record_scan_rows": record_scan_rows,
                "record_filter_rows": record_filter_rows,
                "root_shared_hit_blocks": root.get("Shared Hit Blocks", 0),
                "root_shared_read_blocks": root.get("Shared Read Blocks", 0),
                "execution_ms": top.get("Execution Time")}

    async def scenario():
        conn = await asyncpg.connect(DSN)
        schema = "sales_perf_ci_" + uuid4().hex
        created = False
        try:
            # Validate target before creating anything; no real source/client.
            target = await conn.fetchrow("""SELECT current_database() AS database,
                         current_setting('server_version_num')::int AS version""")
            assert target["database"] == "sales_test" and 160000 <= target["version"] < 170000
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            created = True
            await conn.execute(f'SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL,
                    address text, sort integer, territory_manager_id bigint, force_status text DEFAULT 'open');
                CREATE TABLE users (user_id bigint PRIMARY KEY, full_name text, position text);
                CREATE TABLE control_guest_identity_history (user_id bigint NOT NULL, full_name text NOT NULL,
                    login text NOT NULL, PRIMARY KEY(user_id,full_name,login));
            """)
            for filename in ("002_create_sales_tables.sql", "004_sales_order_type_settings.sql",
                             "023_sales_daily_plans.sql", "036_sales_iiko_pilot.sql", "040_sales_iiko_unknown_metrics.sql",
                             "041_sales_hall_plans.sql", "049_sales_plan_hall_methods.sql"):
                await conn.execute((ROOT / "database" / filename).read_text(encoding="utf-8"))
            await conn.executemany("INSERT INTO restaurants(key,name) VALUES($1,$1)", [(k,) for k in keys])
            await conn.execute("INSERT INTO sales_order_type_settings(id,mapping) VALUES(1,$1::jsonb)",
                               json.dumps(mapping, ensure_ascii=False))
            await conn.execute("""
                INSERT INTO sales_imports(restaurant_key,filename,file_path,status,processed_at)
                SELECT r.key,d::date::text,'synthetic','completed',now()
                FROM restaurants r CROSS JOIN generate_series($1::date,$2::date-1,interval '1 day') d
            """, start,end)
            await conn.execute("""
                INSERT INTO sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint,observed_at)
                SELECT restaurant_key,filename::date,id,repeat('a',64)||':'||repeat('b',64)||':'||repeat('c',64),now()
                FROM sales_imports
            """)
            await conn.execute("""
                INSERT INTO sales_records(import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                SELECT i.id,i.restaurant_key,i.filename::date,NULL,
                       (h*10+p*25)::numeric, (ARRAY['Cash','Delivery','App','Kiosk'])[p],
                       jsonb_build_object('opening_hour',h,'check_count',p,
                           'iiko_hour_checks_contribution',CASE WHEN p=1 THEN 10 ELSE 0 END,
                           'iiko_hour_discount_contribution',CASE WHEN p=1 THEN '1.00' ELSE '0.00' END)
                FROM sales_imports i CROSS JOIN generate_series(9,$1::integer) h CROSS JOIN generate_series(1,4) p
            """, 8+hours)
            assert row_count == await conn.fetchval("SELECT count(*) FROM sales_records")
            assert row_count <= 100000
            await conn.execute("ANALYZE sales_records")
            await conn.execute("ANALYZE sales_iiko_snapshots")
            await conn.execute("SET statement_timeout='5s'")

            class Pool:
                @asynccontextmanager
                async def acquire(self):
                    yield conn
            async def allowed(user):
                return None
            monkeypatch.setattr(sales.db,"get_pool",lambda app:Pool())
            monkeypatch.setattr(sales,"_allowed_rests",allowed)
            monkeypatch.setattr(sales,"datetime",Clock)
            report = {}
            for channel in (None,"kiosk"):
                captured=[]
                body={"period":"custom","date_from":start.isoformat(),
                      "date_to":(end-timedelta(days=1)).isoformat(),"restaurant_keys":keys}
                if channel:
                    body["channel"]=channel
                with conn.query_logger(captured.append):
                    response=await sales.sales_dashboard.__wrapped__(
                        Request(body=body,admin={"user_id":1,"is_super_admin":True}))
                    await asyncio.sleep(0)
                assert response.status==200,response.text
                executive=[q for q in captured if "AS payment_activity" in q.query
                           and "AS iiko_rows" in q.query]
                assert len(executive)==2  # Current and comparison, no N+1.
                current=[q for q in executive if tuple(q.args[:2])==(start,end)]
                assert len(current)==1
                candidate=current[0]
                assert len(candidate.args)==(4 if channel else 3) and set(candidate.args[2])==set(keys)
                methods=["Kiosk"] if channel else None
                if channel:
                    assert list(candidate.args[3])==methods
                prior_args=candidate.args[:3]
                where="WHERE sr.sale_date >= $1 AND sr.sale_date < $2 AND sr.restaurant_key = ANY($3)"
                query_base=reference_sql(where,channel)
                variants={"reference_802":(query_base,prior_args,lambda rows:reference_metrics(rows,methods)),
                          "compact":(candidate.query,candidate.args,lambda rows:compact_metrics(rows,methods))}
                metrics={}
                sizes={}
                async def measure(label):
                    query,args,aggregate=variants[label]
                    ts=time.perf_counter()
                    rows=await conn.fetch(query,*args)
                    sql_ms=(time.perf_counter()-ts)*1000
                    ts=time.perf_counter()
                    result=aggregate(rows)
                    python_ms=(time.perf_counter()-ts)*1000
                    return sql_ms,python_ms,len(rows),result
                for _ in range(2):
                    for label in variants:
                        _,_,sizes[label],metrics[label]=await measure(label)
                assert_parity(metrics["reference_802"],metrics["compact"])
                assert all(item["checks"]==(days*hours*(4 if channel else 10))
                           for item in metrics["compact"][0].values())
                assert sizes["reference_802"]==row_count
                assert sizes["compact"]==14*(1 if channel else 4)
                samples={label:[] for label in variants}
                for index in range(warm_runs):
                    order=("reference_802","compact") if index%2==0 else ("compact","reference_802")
                    for label in order:
                        sql_ms,python_ms,n,result=await measure(label)
                        assert n==sizes[label] and result==metrics[label]
                        samples[label].append((sql_ms,python_ms))
                mode={"actual_handler_executive_queries":len(executive)}
                for label,(query,args,_) in variants.items():
                    raw=await conn.fetchval("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+query,*args)
                    doc=json.loads(raw) if isinstance(raw,str) else raw
                    values=samples[label]
                    mode[label]={"result_rows":sizes[label],
                                 "query_and_transfer":timing([s for s,_ in values]),
                                 "python_representation":timing([p for _,p in values]),
                                 "total":timing([s+p for s,p in values]),
                                 "plan":plan_summary(doc)}
                report[channel or "all"]=mode
            if days == 367:
                # The actual handler rejects a 368-day request before querying.
                captured=[]
                body={"period":"custom","date_from":(start-timedelta(days=1)).isoformat(),
                      "date_to":(end-timedelta(days=1)).isoformat(),"restaurant_keys":keys}
                with conn.query_logger(captured.append):
                    invalid=await sales.sales_dashboard.__wrapped__(
                        Request(body=body,admin={"user_id":1,"is_super_admin":True}))
                    await asyncio.sleep(0)
                assert invalid.status==400, invalid.text
                assert not [q for q in captured if "AS payment_activity" in q.query
                            and "AS iiko_rows" in q.query]

                # Leave the independent total untouched but remove selected-channel
                # evidence at the inclusive first and last dates. This tests that
                # partial coverage cannot vanish during a whole-year aggregation.
                await conn.execute("""
                    DELETE FROM sales_records WHERE restaurant_key=$1
                      AND sale_date=ANY($2::date[]) AND payment_method='Kiosk'
                """, keys[-1], [start,end-timedelta(days=1)])
                from utils.sales_executive_compact import executive_compact_sql
                where="WHERE sr.sale_date >= $1 AND sr.sale_date < $2 AND sr.restaurant_key = ANY($3)"
                args=[start,end,keys]
                for methods in (None,["Kiosk"]):
                    filtered=methods is not None
                    discounts="(sr.extra_data::jsonb->>'reported_discount')::numeric"
                    if not filtered:
                        discounts=f"COALESCE({discounts}, (sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric)"
                    base=await conn.fetch(reference_sql(where,filtered),*args)
                    compact=await conn.fetch(executive_compact_sql(
                        where,discounts_value=discounts,channel_filtered=filtered,other=False,
                        method_index=4 if filtered else None),*([*args,methods] if filtered else args))
                    result=compact_metrics(compact,methods)
                    assert_parity(reference_metrics(base,methods),result)
                    assert result[1]=={keys[-1]}
                    assert result[0][keys[-1]]["checks"]==(None if filtered else days*hours*10)
                    assert len(compact)==14*(1 if filtered else 4)+1
                report["boundary_partial_parity"]=True
                report["rejects_368_days"]=True
            # Differential cases: synthetic evidence only, exact #802
            # reference and compact query under identical date/point filters.
            from decimal import Decimal
            from utils.sales_executive_compact import executive_compact_sql

            case_day=end+timedelta(days=2)
            async def add_case(point,day,entries,*,iiko=True,suffix="main"):
                import_id=await conn.fetchval("""
                    INSERT INTO sales_imports(restaurant_key,filename,file_path,status,processed_at)
                    VALUES($1,$2,'synthetic','completed',now()) RETURNING id
                """, keys[point],day.isoformat()+"-"+suffix)
                if iiko:
                    await conn.execute("""
                        INSERT INTO sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint,observed_at)
                        VALUES($1,$2,$3,repeat('a',64),now())
                    """, keys[point],day,import_id)
                await conn.executemany("""
                    INSERT INTO sales_records(import_id,restaurant_key,sale_date,payment_method,quantity,total_amount,extra_data)
                    VALUES($1,$2,$3,$4,$5,$6,$7::jsonb)
                """,[(import_id,keys[point],day,method,qty,Decimal(str(amount)),json.dumps(extra))
                     for method,qty,amount,extra in entries])

            def bucket(method,h,amount,ind=None,pay=None,*,qty=None,legacy=False,discount="0.00"):
                extra={"opening_hour":h,"iiko_hour_discount_contribution":discount,
                       "reported_discount":discount}
                if ind is not None:
                    extra["iiko_hour_checks_contribution"]=ind
                if pay is not None:
                    extra["check_count"]=pay
                if legacy:
                    extra["source_restaurant"]="synthetic"
                return method,qty,amount,extra

            # Complete true zero, raw NULL/empty/unmapped methods, exact cents.
            await add_case(0,case_day,[
                bucket("Cash",10,"12.34",4,0,discount="1.25"),
                bucket("Kiosk",10,"0.00",0,2),
                bucket(None,10,"3.21",0,1),
                bucket("",10,"4.56",0,1),
                bucket("Unmapped",11,"0.00",0,0)])
            # Four whole missing-payment hours, 94 independent checks, all
            # known totals remain; no selected Kiosk row on this point/day.
            await add_case(1,case_day,[
                bucket("Cash",10,"1.01",5,3),
                bucket("Delivery",10,"2.02",0,2),
                *[bucket(m,h,"3.03",n if m=="Cash" else 0)
                   for h,n in ((11,20),(12,24),(13,25),(14,25)) for m in ("Cash","Delivery")]])
            # Duplicate bucket despite equal totals and amount/discount
            # cancellations; independent activity remains true.
            await add_case(2,case_day,[
                bucket("Cash",10,"5.01",2,1,discount="1.00"),
                bucket("Cash",10,"-5.01",0,1,discount="-1.00")])
            # Validated numeric parsing must reject all malformed values.
            await add_case(3,case_day,[
                bucket("Cash",10,"1.00","NaN","NaN"),
                bucket("Delivery",11,"2.00",-1,-1),
                bucket("App",12,"3.00",1.5,1.5),
                bucket("Kiosk",13,"4.00",2147483648,2147483648),
                bucket("Cash",14,"5.00","bad","bad")])
            await add_case(4,case_day,[bucket("Kiosk","bad","6.00",1,1)])
            # Excel-only legacy quantity fallback and explicit zero stay valid.
            await add_case(5,case_day,[
                bucket("Cash",10,"8.00",qty=4,legacy=True),
                bucket(None,11,"0.00",pay=0)],iiko=False)
            # Mixed point/day: one iiko hour and one Excel-only hour.
            await add_case(6,case_day,[bucket("Cash",10,"9.00",2,2)])
            await add_case(6,case_day,[bucket("Delivery",11,"3.00",qty=2,legacy=True)],
                           iiko=False,suffix="excel")
            # Cross-hour cancellation cannot verify each mismatching hour.
            await add_case(7,case_day,[
                bucket("Cash",10,"3.00",3,4),bucket("Delivery",10,"1.00",0,0),
                bucket("Cash",11,"2.00",3,2),bucket("Delivery",11,"1.00",0,0)])
            marker=bucket(None,0,"0.00",0,0)
            marker[3]["iiko_confirmed_empty"]=True
            await add_case(8,case_day,[marker])
            # Existing legacy fallback semantics in an iiko-labelled bucket
            # are preserved exactly, not broadened or silently changed.
            await add_case(9,case_day,[bucket("Cash",10,"7.00",2,qty=2,legacy=True)])
            # Three additional whole missing hours (12+15+17), and a complete
            # Kiosk day at the same point later: selected-period uncertainty persists.
            await add_case(10,case_day,[
                bucket("Cash",9,"1.00",2,2),
                *[bucket(m,h,"2.00",n if m=="Cash" else 0)
                   for h,n in ((10,12),(11,15),(12,17)) for m in ("Cash","Delivery")]])
            await add_case(10,case_day+timedelta(days=1),[bucket("Kiosk",10,"10.00",2,2)])
            # The excluded point and out-of-window date must never enter output.
            await add_case(11,case_day,[bucket("Kiosk",10,"999999.00",99,99)])
            await add_case(0,case_day-timedelta(days=1),[bucket("Kiosk",10,"999999.00",99,99)])

            async def differential(first,last,scope,methods=None,other=False,cutoff=None):
                where="WHERE sr.sale_date >= $1 AND sr.sale_date < $2 AND sr.restaurant_key = ANY($3)"
                if cutoff is not None:
                    where+=" AND "+sales._sales_completed_hour_condition(cutoff)
                args=[first,last,scope]
                filtered=methods is not None
                discounts="(sr.extra_data::jsonb->>'reported_discount')::numeric"
                if not filtered:
                    discounts=f"COALESCE({discounts}, (sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric)"
                ref=await conn.fetch(reference_sql(where,filtered),*args)
                compact=await conn.fetch(executive_compact_sql(
                    where,discounts_value=discounts,channel_filtered=filtered,other=other,
                    method_index=len(args)+1 if filtered else None),*([*args,methods] if filtered else args))
                outcome=reference_metrics(ref,methods,other)
                assert_parity(outcome,compact_metrics(compact,methods))
                assert keys[11] not in outcome[0] and keys[11] not in outcome[1]
                return outcome

            scopes=keys[:11]
            full,unknown=await differential(case_day,case_day+timedelta(days=2),scopes)
            assert full[keys[0]]["checks"]==4 and full[keys[8]]["checks"]==0 and full[keys[5]]["checks"]==4
            assert full[keys[1]]["checks"]==99 and full[keys[10]]["checks"]==48
            assert {keys[i] for i in (1,2,3,4,6,7,10)} <= unknown
            assert keys[0] not in unknown and keys[5] not in unknown and keys[8] not in unknown
            kiosk,unknown_kiosk=await differential(case_day,case_day+timedelta(days=2),scopes,["Kiosk"])
            assert kiosk[keys[10]]["checks"] is None and keys[1] in unknown_kiosk
            assert keys[1] not in kiosk  # separate uncertainty, no invented channel
            await differential(case_day,case_day+timedelta(days=2),scopes,["Cash"])
            await differential(case_day,case_day+timedelta(days=2),scopes,list(mapping),other=True)
            await differential(case_day,case_day+timedelta(days=2),scopes,cutoff=11)
            later,unknown_later=await differential(case_day+timedelta(days=1),
                                                   case_day+timedelta(days=2),scopes,["Kiosk"])
            assert later[keys[10]]["checks"]==2 and not unknown_later

            # Deliberately visible in CI stdout; no timing threshold or claims
            # about actual production latency or full-density yearly scaling.
            with capsys.disabled():
                print("SALES_EXECUTIVE_COMPACT_BENCHMARK="+json.dumps(
                    {"rows":row_count,"days":days,"hours_per_day":hours,"points":14,"runs":warm_runs,"modes":report},
                    sort_keys=True))
        finally:
            if created:
                await conn.execute("RESET statement_timeout")
                await conn.execute("RESET search_path")
                await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()
    asyncio.run(scenario())
