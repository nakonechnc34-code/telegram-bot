"""Compact read-only Sales executive projection, equivalent to whole-hour reconciliation.

Only trusted internal WHERE/discount expressions and the selected bind position
from the Sales handler are supplied. No connection factory, provider, write,
role, schema, cache or scheduler changes.
"""
from utils.sales_check_values import PAYMENT_CHECKS, IIKO_HOUR_CHECKS, MAX_CHECK_COUNT


def executive_compact_sql(where, *, discounts_value, channel_filtered=False, other=False, method_index=None):
    if channel_filtered:
        if type(method_index) is not int or method_index < 1:
            raise ValueError("invalid method bind")
        match = f"COALESCE(payment_method, '') = ANY(${method_index}::text[])"
        method_filter = f"NOT ({match})" if other else match
    else:
        if method_index is not None or other:
            raise ValueError("unexpected method bind")
        method_filter = "TRUE"
    # Same independent overall/selected payment projections as #802. A
    # present invalid independent value must not fall through to payment.
    checks = "payment" if channel_filtered else "CASE WHEN has_independent THEN independent ELSE payment END"
    selected_checks = "CASE WHEN day_incomplete THEN NULL ELSE checks END" if channel_filtered else "checks"
    selected_rows = "CASE WHEN day_incomplete THEN 0 ELSE check_rows END" if channel_filtered else "check_rows"
    return f"""
    WITH raw AS MATERIALIZED (
        SELECT sr.restaurant_key, sr.payment_method, sr.sale_date AS day,
               CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                    THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
               sr.total_amount AS sales,
               {PAYMENT_CHECKS} AS payment, {IIKO_HOUR_CHECKS} AS independent,
               {discounts_value} AS discounts,
               sr.extra_data::jsonb ? 'iiko_hour_checks_contribution' AS has_independent,
               (snap.import_id IS NOT NULL OR sr.extra_data::jsonb ? 'iiko_hour_checks_contribution') AS is_iiko
        FROM sales_records sr LEFT JOIN sales_iiko_snapshots snap
          ON snap.restaurant_key=sr.restaurant_key AND snap.sale_date=sr.sale_date AND snap.import_id=sr.import_id
        {where}
    ), buckets AS (
        SELECT restaurant_key,payment_method,day,hour,COUNT(*) AS row_count,SUM(sales) AS sales,
               COUNT({checks}) AS check_rows,SUM({checks}) AS checks,
               COUNT(discounts) AS discount_rows,SUM(discounts) AS discounts,
               COUNT(payment) AS payment_check_rows,SUM(payment) AS payment_checks,
               COUNT(*) FILTER (WHERE is_iiko) AS iiko_rows,
               COUNT(independent) AS independent_rows,SUM(independent) AS independent_checks,
               BOOL_OR(sales<>0 OR COALESCE(payment,0)>0) AS payment_activity
        FROM raw GROUP BY 1,2,3,4
    ), hour_flags AS (
        SELECT b.*,
               BOOL_OR(iiko_rows>0) OVER day_window AS day_iiko,
               COALESCE(hour BETWEEN 0 AND 23
                   AND BOOL_AND(row_count=1 AND iiko_rows=1 AND independent_rows=1 AND payment_check_rows=1
                       AND independent_checks BETWEEN 0 AND {MAX_CHECK_COUNT}
                       AND independent_checks=trunc(independent_checks)
                       AND payment_checks BETWEEN 0 AND {MAX_CHECK_COUNT}
                       AND payment_checks=trunc(payment_checks)) OVER hour_window
                   AND SUM(independent_checks) OVER hour_window=SUM(payment_checks) OVER hour_window,
                   FALSE) AS hour_valid
        FROM buckets b
        WINDOW day_window AS (PARTITION BY restaurant_key,day),
               hour_window AS (PARTITION BY restaurant_key,day,hour)
    ), day_flags AS MATERIALIZED (
        SELECT h.*,day_iiko AND BOOL_OR(NOT hour_valid) OVER (PARTITION BY restaurant_key,day) AS day_incomplete
        FROM hour_flags h
    ), compact AS (
        -- Filter only after validating all buckets of each point/day/hour.
        SELECT restaurant_key,payment_method,SUM(row_count)::bigint AS row_count,SUM(sales) AS sales,
               SUM({selected_rows})::bigint AS check_rows,SUM({selected_checks}) AS checks,
               SUM(discount_rows)::bigint AS discount_rows,SUM(discounts) AS discounts,
               SUM(CASE WHEN day_iiko AND NOT hour_valid THEN 0 ELSE payment_check_rows END)::bigint AS payment_check_rows,
               SUM(CASE WHEN day_iiko AND NOT hour_valid THEN NULL ELSE payment_checks END) AS payment_checks,
               BOOL_OR(payment_activity) AS payment_activity,BOOL_OR(day_incomplete) AS iiko_day_incomplete
        FROM day_flags WHERE {method_filter} GROUP BY 1,2
    )
    SELECT 'channel'::text AS kind,restaurant_key,payment_method,row_count,sales,check_rows,checks,
           discount_rows,discounts,payment_check_rows,payment_checks,payment_activity,iiko_day_incomplete
    FROM compact
    UNION ALL
    -- Incomplete points with no selected payment rows must still keep the
    -- selected total unknown. Metadata is never treated as a channel row.
    SELECT 'incomplete',restaurant_key,NULL::text,0::bigint,NULL::numeric,0::bigint,NULL::numeric,
           0::bigint,NULL::numeric,0::bigint,NULL::numeric,FALSE,TRUE
    FROM (SELECT DISTINCT restaurant_key FROM day_flags WHERE day_incomplete) uncertain
    """


def executive_compact_rows(rows):
    selected, incomplete = [], set()
    for row in rows:
        if row["kind"] == "channel":
            selected.append(row)
        elif row["kind"] == "incomplete":
            incomplete.add(row["restaurant_key"])
        else:
            raise ValueError("unexpected compact evidence kind")
    return selected, incomplete
