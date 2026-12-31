WITH selected AS (
    SELECT sr.total_amount
    FROM public.sales_records sr
    WHERE sr.restaurant_key = $1 AND sr.sale_date >= $2::date
      AND sr.sale_date < $2::date + 1
), qualified AS (
    SELECT COALESCE(SUM(total_amount),0)::numeric AS turnover,
           COUNT(*)::bigint AS row_count,
           COUNT(total_amount)::bigint AS amount_count
    FROM selected
)
SELECT turnover,row_count,amount_count FROM qualified;
