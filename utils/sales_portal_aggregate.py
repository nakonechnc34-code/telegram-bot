"""OFF portal Sales aggregate kernel: one current transaction read, no cache/provider."""
import os

MODE="WOKKER_SALES_PORTAL_AGGREGATE_KERNEL"

def enabled():
    return os.getenv(MODE) == "1"

async def aggregate(conn, where, params, *, scoped, historical):
    # where is constructed only by the existing authorized dashboard route.
    # No user SQL, no new scope calculation, no provider calls.
    scoped_sql="WHERE r.key = ANY($3)" if scoped else ""
    stored_days="COUNT(DISTINCT sr.sale_date)" if historical else "0::bigint"
    rows=await conn.fetch(f"""
        WITH facts AS MATERIALIZED (
            SELECT GROUPING(sr.restaurant_key) AS total_row, sr.restaurant_key,
                SUM(sr.total_amount) AS s, SUM(sr.cost_amount) AS c,
                SUM(sr.profit_amount) AS p, SUM(sr.quantity) AS i,
                COUNT(*) AS row_count, BOOL_OR(sr.quantity IS NULL) AS has_iiko_revenue,
                {stored_days} AS stored_days
            FROM sales_records sr {where}
            GROUP BY GROUPING SETS ((sr.restaurant_key),())
        )
        SELECT TRUE AS total_row, NULL::text AS name, NULL::text AS key,
               NULL::bigint AS territory_manager_id, NULL::text AS territory_manager_name,
               NULL::numeric AS total, NULL::numeric AS profit, 0::bigint AS stored_days,
               COALESCE(s,0) AS s, COALESCE(c,0) AS c, COALESCE(p,0) AS p, COALESCE(i,0) AS i,
               row_count, COALESCE(has_iiko_revenue,FALSE) AS has_iiko_revenue
        FROM facts WHERE total_row=1
        UNION ALL
        SELECT FALSE, r.name, r.key,
               CASE WHEN lower(btrim(COALESCE(u.position,'')))='тайный гость' THEN NULL ELSE r.territory_manager_id END,
               CASE WHEN lower(btrim(COALESCE(u.position,'')))='тайный гость' THEN NULL ELSE u.full_name END,
               f.s, f.p, COALESCE(f.stored_days,0),
               NULL,NULL,NULL,NULL,NULL,NULL
        FROM restaurants r LEFT JOIN users u ON u.user_id=r.territory_manager_id
        LEFT JOIN facts f ON f.total_row=0 AND f.restaurant_key=r.key
        {scoped_sql}
        ORDER BY total_row DESC,total DESC NULLS LAST,name
    """,*params)
    if not rows or rows[0]["total_row"] is not True or any(r["total_row"] for r in rows[1:]):
        raise RuntimeError("Sales aggregate invariant failed")
    return rows[0],rows[1:]
