BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL ROLE sales_history_extract;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL timezone='Europe/Moscow';
WITH k AS (
 SELECT key FROM public.restaurants WHERE key=:'approved_key'
 AND btrim(name)=:'approved_name'
 AND (SELECT count(*) FROM public.restaurants WHERE lower(btrim(name))=lower(:'approved_name'))=1
 AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис'
 AND lower(btrim(coalesce(force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
), rr AS (
 SELECT id,import_id,total_amount,payment_method,
   CASE WHEN (extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
        THEN (extra_data::jsonb->>'opening_hour')::int END AS hour
 FROM public.sales_records
 WHERE restaurant_key=(SELECT key FROM k) AND sale_date=:'approved_day'::date
), a AS (
 SELECT count(*) n,count(total_amount) nonnull,count(DISTINCT id) distinct_ids,
        count(import_id) nonnull_imports,count(DISTINCT import_id) imports,min(import_id) import_id,
        count(hour) valid_hours,count(DISTINCT ROW(hour,payment_method)) groups,
        sum(total_amount) amount,
        encode(sha256(convert_to(coalesce(string_agg(
          jsonb_build_array(id,import_id,total_amount,hour,payment_method)::text,E'\n' ORDER BY id),''),'UTF8')),'hex') row_sha
 FROM rr
), p AS (
 SELECT a.row_sha,s.fingerprint,s.observed_at,i.processed_at,
   ((SELECT count(*) FROM k)=1 AND a.n>0 AND a.nonnull=a.n AND a.distinct_ids=a.n
     AND a.nonnull_imports=a.n AND a.imports=1 AND a.valid_hours=a.n
     AND a.amount>0 AND a.amount=:'expected_total'::numeric AND a.groups=:'expected_groups'::int
     AND s.import_id=a.import_id
     AND i.restaurant_key=(SELECT key FROM k) AND i.status='completed' AND i.rows_count=a.n
     AND (SELECT count(*) FROM public.sales_records WHERE import_id=a.import_id)=a.n
     AND s.fingerprint~'^[a-f0-9]{64}(:[a-f0-9]{64}){0,2}$'
     AND s.observed_at>=(((:'approved_day'::date+1)::timestamp) AT TIME ZONE 'Europe/Moscow')
     AND s.observed_at<=:'archive_at'::timestamptz
     AND i.processed_at>=(((:'approved_day'::date+1)::timestamp) AT TIME ZONE 'Europe/Moscow')
     AND i.processed_at<=:'archive_at'::timestamptz
     AND EXISTS(SELECT FROM public.sales_iiko_snapshots z WHERE z.restaurant_key=(SELECT key FROM k)
         AND z.sale_date=:'approved_day'::date GROUP BY restaurant_key,sale_date HAVING count(*)=1)
    ) AS local_ok
 FROM a LEFT JOIN public.sales_iiko_snapshots s
 ON s.restaurant_key=(SELECT key FROM k) AND s.sale_date=:'approved_day'::date
 LEFT JOIN public.sales_imports i ON i.id=s.import_id
)
SELECT CASE WHEN local_ok THEN 'PASS|'||encode(sha256(convert_to(jsonb_build_array(
  'wokker-historical-sales-v1',:'approved_key',:'approved_day'::date,row_sha,fingerprint,
  observed_at AT TIME ZONE 'UTC',processed_at AT TIME ZONE 'UTC',:'archive_sha')::text,'UTF8')),'hex')
 ELSE 'HOLD' END
FROM p;
ROLLBACK;
