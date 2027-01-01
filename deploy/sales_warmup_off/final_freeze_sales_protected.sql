-- FINAL FREEZE: conservative Sales protected-row comparison, exact #895 schema.
-- Approved refill window: Moscow dates 2026-12-30 through 2026-12-31 only.
-- No data writes, external calls, raw rows, recipient IDs, or credentials.
-- Run source and isolated candidate on the same frozen interval, using same GUCs.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL row_security=off;
SET LOCAL statement_timeout='90s';
SET LOCAL lock_timeout='3s';
SET LOCAL TimeZone='UTC';
SET LOCAL DateStyle='ISO, YMD';
SET LOCAL IntervalStyle='postgres';
SET LOCAL bytea_output='hex';
SET LOCAL extra_float_digits=3;
SET LOCAL lc_numeric='C';
SET LOCAL lc_monetary='C';

-- #895 utils/iiko_sales_worker.py:161-257 and routes/sales.py:1264-1309.
-- Require positive import provenance, complete record count, exact scope and
-- no other-source records. Uncertain/orphan rows and tombstones remain protected.
WITH eligible AS MATERIALIZED (
 SELECT s.restaurant_key,s.sale_date,s.import_id
 FROM public.sales_iiko_snapshots s
 JOIN public.sales_imports i ON i.id=s.import_id AND i.restaurant_key=s.restaurant_key
 WHERE s.sale_date BETWEEN DATE '2026-12-30' AND DATE '2026-12-31'
 AND i.filename='Автоимпорт iikoCloud' AND i.file_path='' AND i.status='completed'
 AND i.uploaded_by IS NULL AND i.error_message IS NULL
 AND s.observed_at IS NOT NULL AND i.rows_count>0
 AND i.rows_count=(SELECT count(*) FROM public.sales_records r WHERE r.import_id=i.id)
 AND NOT EXISTS(SELECT 1 FROM public.sales_records r WHERE r.import_id=i.id
 AND (r.restaurant_key,r.sale_date) IS DISTINCT FROM (s.restaurant_key,s.sale_date))
 AND NOT EXISTS(SELECT 1 FROM public.sales_records r
 WHERE (r.restaurant_key,r.sale_date)=(s.restaurant_key,s.sale_date)
 AND r.import_id IS DISTINCT FROM s.import_id)
), fingerprints AS MATERIALIZED (
 SELECT 'sales_records_protected' rel,encode(sha256(convert_to(t::text,'UTF8')),'hex') h
 FROM public.sales_records t WHERE NOT EXISTS(SELECT 1 FROM eligible e
 WHERE (t.import_id,t.restaurant_key,t.sale_date)=(e.import_id,e.restaurant_key,e.sale_date))
 UNION ALL SELECT 'sales_imports_protected',encode(sha256(convert_to(t::text,'UTF8')),'hex')
 FROM public.sales_imports t WHERE NOT EXISTS (SELECT 1 FROM eligible e WHERE e.import_id=t.id)
 UNION ALL SELECT 'sales_snapshots_protected',encode(sha256(convert_to(t::text,'UTF8')),'hex')
 FROM public.sales_iiko_snapshots t WHERE NOT EXISTS(SELECT 1 FROM eligible e
 WHERE (t.import_id,t.restaurant_key,t.sale_date)=(e.import_id,e.restaurant_key,e.sale_date))
 UNION ALL SELECT 'sales_summary_protected',encode(sha256(convert_to(t::text,'UTF8')),'hex')
 FROM public.sales_daily_summary t WHERE NOT EXISTS(SELECT 1 FROM eligible e
 WHERE (t.restaurant_key,t.summary_date)=(e.restaurant_key,e.sale_date))
 UNION ALL SELECT 'sales_replaced_records_all',encode(sha256(convert_to(t::text,'UTF8')),'hex')
 FROM public.sales_iiko_replaced_records t
 UNION ALL SELECT 'sales_manual_turnover_all',encode(sha256(convert_to(t::text,'UTF8')),'hex')
 FROM public.sales_manual_turnover t
 -- Rating worker only imports iiko facts; older facts still protected here.
 UNION ALL SELECT 'sales_rating_facts_outside_window',encode(sha256(convert_to(t::text,'UTF8')),'hex')
 FROM public.sales_rating_daily_facts t
 WHERE t.sale_date NOT BETWEEN DATE '2026-12-30' AND DATE '2026-12-31'
), expected(rel) AS (VALUES ('sales_records_protected'),('sales_imports_protected'),
 ('sales_snapshots_protected'),('sales_summary_protected'),('sales_replaced_records_all'),
 ('sales_manual_turnover_all'),('sales_rating_facts_outside_window')
), d AS (
 SELECT e.rel,count(f.h) n,encode(sha256(coalesce(
 string_agg(decode(f.h,'hex'),''::bytea ORDER BY f.h COLLATE "C"),''::bytea)),'hex') h
 FROM expected e LEFT JOIN fingerprints f USING(rel) GROUP BY e.rel
)
SELECT 'PROTECTED|'||rel||'|'||n||'|'||h FROM d ORDER BY rel COLLATE "C";

-- Dispatches are NOT repeatable iiko data; preserve journal before enabling.
-- Exact per-bucket full-row digest, no chat/topic/territory identifiers exposed.
SELECT 'DISPATCH|'||((scheduled_at AT TIME ZONE 'Europe/Moscow')::date)::text||'|'||
 state||'|'||count(*)||'|'||encode(sha256(string_agg(
 sha256(convert_to(t::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(t::text,'UTF8')),'hex') COLLATE "C")),'hex')
FROM public.sales_telegram_dispatches t
GROUP BY (scheduled_at AT TIME ZONE 'Europe/Moscow')::date,state
ORDER BY (scheduled_at AT TIME ZONE 'Europe/Moscow')::date,state COLLATE "C";
ROLLBACK;
