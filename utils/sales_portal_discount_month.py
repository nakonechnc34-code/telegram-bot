"""OFF Sales mobile paired-month discount metric, no check reconciliation needed."""
import os

MODE="WOKKER_SALES_PORTAL_DISCOUNT_MONTH_KERNEL"

def enabled():
    return os.getenv(MODE)=="1"

async def paired_months(conn, current_start,current_end,previous_start,previous_end, scoped_keys):
    # Existing portal always computes an explicit authorized restaurant list.
    # No queries for unscoped/unknown points, no cache or provider fallback.
    if type(scoped_keys) is not list:
        raise RuntimeError("Sales month scope unavailable")
    rows=await conn.fetch("""
        SELECT CASE WHEN sr.sale_date >= $1 AND sr.sale_date < $2 THEN 0 ELSE 1 END AS period,
               sr.restaurant_key, COALESCE(SUM(sr.total_amount),0) AS sales,
               CASE WHEN COUNT(COALESCE((sr.extra_data::jsonb->>'reported_discount')::numeric,
                                       (sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric))=COUNT(*)
                    THEN SUM(COALESCE((sr.extra_data::jsonb->>'reported_discount')::numeric,
                                      (sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric))
                    END AS discounts
        FROM sales_records sr
        WHERE ((sr.sale_date >= $1 AND sr.sale_date < $2) OR
               (sr.sale_date >= $3 AND sr.sale_date < $4))
          AND sr.restaurant_key=ANY($5::text[])
        GROUP BY 1,sr.restaurant_key
        ORDER BY 1,sr.restaurant_key
    """,current_start,current_end,previous_start,previous_end,scoped_keys)
    periods=({}, {})
    for row in rows:
        periods[row["period"]][row["restaurant_key"]]={"sales":float(row["sales"]),
            "discounts":float(row["discounts"]) if row["discounts"] is not None else None}
    return periods
