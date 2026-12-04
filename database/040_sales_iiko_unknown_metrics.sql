-- OLAP revenue buckets do not carry independently verified check or discount metrics.
ALTER TABLE sales_records ALTER COLUMN quantity DROP NOT NULL;

UPDATE sales_records sr
SET quantity = NULL,
    discount_amount = NULL,
    extra_data = sr.extra_data - ARRAY['check_count', 'reported_discount']
FROM sales_iiko_snapshots s
WHERE sr.import_id = s.import_id
  AND (sr.quantity IS NOT NULL OR sr.discount_amount IS NOT NULL
       OR sr.extra_data ?| ARRAY['check_count', 'reported_discount']);

WITH iiko_days AS (
    SELECT DISTINCT sr.restaurant_key, sr.sale_date
    FROM sales_iiko_snapshots s
    JOIN sales_records sr ON sr.import_id = s.import_id
), day_items AS (
    SELECT r.restaurant_key, r.sale_date, COALESCE(SUM(r.quantity), 0) AS items
    FROM iiko_days JOIN sales_records r USING (restaurant_key, sale_date)
    GROUP BY r.restaurant_key, r.sale_date
)
UPDATE sales_daily_summary d
SET total_transactions = NULL, avg_check = NULL, total_items_sold = day_items.items
FROM day_items
WHERE d.restaurant_key = day_items.restaurant_key AND d.summary_date = day_items.sale_date
  AND (d.total_transactions IS NOT NULL OR d.avg_check IS NOT NULL
       OR d.total_items_sold IS DISTINCT FROM day_items.items);
