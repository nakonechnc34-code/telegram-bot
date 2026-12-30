"""Private PG17 fixture only: one bounded, versioned mobile report per approved shape."""
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import os
import time

import asyncpg
from utils.sales_overview_bridge import CLOCK, LIMIT, HISTORY_WINDOWS

DB = "wokker_sales_fence_lab"
ALL = [f"f{n:02}" for n in range(1, 19)]
SCOPES = (ALL, ["f01"], ["f01","f03"], ["f02","f04"])


def horizon(view):
    # 63 days include both monthly discount windows and today; 90-day
    # comparisons need 180 completed days plus the current qualification.
    return max(62, 2 * HISTORY_WINDOWS.get(view, 0))


class ConnectionView:
    def __init__(self, conn):
        self.conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self.conn


def shape(keys, view, refresh):
    return not refresh and ((view == "mobile" and keys == ALL)
                            or (view in HISTORY_WINDOWS and keys in SCOPES))


FENCE = """
 SELECT e.token, ARRAY(SELECT d.token FROM sales_history_lab.day_revision d
             WHERE d.restaurant_key=ANY($1::text[]) AND d.sale_date BETWEEN $2::date-$3::int AND $2
             ORDER BY d.restaurant_key,d.sale_date) AS pins
 FROM sales_history_lab.epoch e WHERE e.singleton
"""


async def version(db, keys, day, view):
    days = horizon(view)
    row = await db.fetchrow(FENCE, keys, day, days)
    if row is None or len(row["pins"]) != (days + 1) * len(keys):
        raise ValueError("incomplete version")
    return row["token"], row["pins"]


async def saved(db, keys, day, hour, view):
    # One MVCC statement: never check pins on a different snapshot than the report.
    body = await db.fetchval("""
        WITH current_version AS (""" + FENCE + """)
        SELECT p.payload FROM public.fixture_mobile_projection p CROSS JOIN current_version c
        WHERE p.keys=$1 AND p.day=$2 AND p.hour=$4 AND p.view=$5
          AND p.epoch=c.token AND p.pins=c.pins AND cardinality(c.pins)=($3+1)*cardinality(p.keys)
        """, keys, day, horizon(view), hour, view)
    if body is None or not 1 <= len(body) <= LIMIT - 4096:
        raise ValueError("HOLD")
    return body


async def build(conn, keys, view):
    from routes.sales import _dashboard_for_scope
    if not shape(keys, view, False):
        raise ValueError("shape")
    start = time.perf_counter()
    now = datetime.now(CLOCK)
    day = now.date()
    first, last = (day, day) if view == "mobile" else (day-timedelta(days=HISTORY_WINDOWS[view]), day-timedelta(days=1))
    async with conn.transaction(isolation="repeatable_read"):
        if not await conn.fetchval("""SELECT current_database()='wokker_sales_fence_lab'
            AND current_user='fixture_projection_writer' AND current_setting('server_version_num')::int/10000=17"""):
            raise ValueError("fixture refused")
        epoch, pins = await version(conn, keys, day, view)
        # Compare actual source with the independent generator's expected bucket coordinates.
        # Missing or duplicated buckets, or missing payment/amount cannot certify zero.
        missing = await conn.fetchval("""
            WITH actual AS (
              SELECT restaurant_key,sale_date,(extra_data->>'opening_hour')::int h,payment_method p,
                count(*) n,count(total_amount) nonnull,
                count(*) FILTER(WHERE extra_data->>'check_count' IS NOT NULL
                  AND extra_data->>'iiko_hour_checks_contribution' IS NOT NULL
                  AND extra_data->>'iiko_hour_discount_contribution' IS NOT NULL) known
              FROM sales_records WHERE restaurant_key=ANY($1::text[]) AND sale_date BETWEEN $2::date-$4::int AND $2
              GROUP BY 1,2,3,4
            ), expected AS (
              SELECT k,d,h,'P'||p AS p FROM unnest($1::text[]) k
              CROSS JOIN LATERAL (SELECT $2::date-i AS d FROM generate_series(0,$4::int) i) dates
              CROSS JOIN generate_series(0,23) h CROSS JOIN generate_series(1,4) p
              WHERE (d=$2 AND h <= $3) OR (d<$2 AND h IN (9,11,13,15,17,19))
            )
            SELECT EXISTS(SELECT FROM expected e FULL JOIN actual a
               ON (a.restaurant_key,a.sale_date,a.h,a.p)=(e.k,e.d,e.h,e.p)
               WHERE e.k IS NULL OR a.n IS DISTINCT FROM 1 OR a.nonnull IS DISTINCT FROM 1 OR a.known IS DISTINCT FROM 1)
        """, keys, day, now.hour, horizon(view))
        if missing:
            raise ValueError("HOLD incomplete source")
        if not await conn.fetchval("""
            SELECT count(DISTINCT restaurant)=cardinality($1::text[]) FROM wokker_iiko_kernel_lab.sales_current
            JOIN fixture_pin USING(account,revision,restaurant,mapping,business_day,generation,digest,observed_at)
            WHERE restaurant=ANY($1) AND business_day=$2 AND freshness='fresh'""", keys, day):
            raise ValueError("HOLD source")
        # Today comes from the independently published kernel, not just from the
        # materialized legacy records. A raw-only correction today must HOLD.
        drift = await conn.fetchval("""
            WITH original AS (
              SELECT restaurant, (v->>'hour')::int AS h, v->>'payment' AS pay, (v->>'amount')::numeric AS amount,
                 (v->>'payment_checks')::numeric AS checks, (v->>'hour_checks')::numeric AS hour_checks,
                 (v->>'hour_discount')::numeric AS discount
              FROM wokker_iiko_kernel_lab.sales_current
              CROSS JOIN LATERAL jsonb_array_elements(payload) v
              WHERE restaurant=ANY($1::text[]) AND business_day=$2
            ), materialized AS (
              SELECT restaurant_key,(extra_data->>'opening_hour')::int,payment_method,total_amount,
                (extra_data->>'check_count')::numeric,(extra_data->>'iiko_hour_checks_contribution')::numeric,
                (extra_data->>'iiko_hour_discount_contribution')::numeric FROM sales_records
              WHERE restaurant_key=ANY($1::text[]) AND sale_date=$2
            )
            SELECT EXISTS((TABLE original EXCEPT ALL TABLE materialized)
                        UNION ALL (TABLE materialized EXCEPT ALL TABLE original))""",keys,day)
        if drift:
            raise ValueError("HOLD source disagreement")
        body = {"period": "1d" if view=="mobile" else "custom", "mobile_summary": True}
        result = await _dashboard_for_scope(ConnectionView(conn), body, portal=True,
            now_moscow=now, home_preview=False, date_from=first,date_to=last,allowed=keys,scoped_keys=keys,
            live_turnover="include" if view=="mobile" else None)
        if result.status != 200 or not 1 <= len(result.body) <= LIMIT-4096:
            raise ValueError("invalid projection")
        await conn.execute("""
            INSERT INTO fixture_mobile_projection(keys,day,hour,view,epoch,pins,payload)
            VALUES($1,$2,$3,$4,$5,$6,$7) ON CONFLICT(keys,view)
            DO UPDATE SET day=excluded.day,hour=excluded.hour,epoch=excluded.epoch,pins=excluded.pins,
                          payload=excluded.payload""", keys,day,now.hour,view,epoch,pins,result.body)
    return (time.perf_counter()-start)*1000


async def main():
    if os.getenv("SALES_LAB")!="1" or os.getuid()!=10004 or os.getenv("DATABASE_URL"):
        raise RuntimeError("fixture refused")
    os.environ.update(DATABASE_URL="unused", ADMIN_PASSWORD="unused")
    import sys
    conn=await asyncpg.connect(host="/var/run/postgresql",database=DB,user="fixture_projection_writer",
                              password="local_projection_only",command_timeout=8)
    try:
        cases = [(ALL,"mobile")] + [(keys,view) for keys in SCOPES for view in HISTORY_WINDOWS]
        if sys.argv[1:]==["--week-only"]:
            cases = [(["f01"],"week")]
        elif sys.argv[1:]==["--quarter-only"]:
            cases = [(keys,"quarter") for keys in SCOPES]
        elif sys.argv[1:]==["--corrected-f01"]:
            cases = [(keys,view) for keys in SCOPES if "f01" in keys for view in HISTORY_WINDOWS]
        elif sys.argv[1:]:
            raise ValueError("unexpected option")
        for keys,view in cases:
            print("BUILD_MS",view,len(keys),round(await build(conn,keys,view),2),flush=True)
    finally:
        await conn.close()


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
