-- Separate OFF historical review; never invoke from live Sales or iiko gate.
-- Bind psql variables privately: approved_name, approved_day, expected_total,
-- expected_groups, archive_at, include_evidence ('true'/'false'), expected_db_path.
-- Only when explicitly opted in and metadata matches emits an internal digest;
-- the caller must suppress that digest in logs. No source rows or paths returned.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL timezone='Europe/Moscow';
WITH candidates AS (
 SELECT key,name,force_status FROM public.restaurants
 WHERE lower(btrim(name))=lower(:'approved_name')
), k AS (
 SELECT key FROM candidates WHERE (SELECT count(*) FROM candidates)=1
 AND btrim(name)=:'approved_name' AND lower(btrim(key))<>'office'
 AND lower(btrim(name))<>'офис'
 AND lower(btrim(coalesce(force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
 AND :'approved_day'::date < (now() AT TIME ZONE 'Europe/Moscow')::date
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
 sum(total_amount) amount
 FROM rr
), gp AS (
 SELECT hour,payment_method,count(*) n,sum(total_amount)::numeric(24,2)::text amount
 FROM rr GROUP BY hour,payment_method
), digest AS (
 SELECT encode(sha256(convert_to(coalesce(string_agg(
    hour::text||'|'||coalesce(encode(convert_to(payment_method,'UTF8'),'hex'),'~')||'|'||n::text||'|'||amount,
    E'\n' ORDER BY hour,coalesce(encode(convert_to(payment_method,'UTF8'),'hex'),'~') COLLATE "C"),''),'UTF8')),'hex') h
 FROM gp
), evidence AS (
 SELECT a.*,i.filename,i.file_path,i.status,i.rows_count,i.processed_at,
 (SELECT count(*) FROM public.sales_records WHERE import_id=a.import_id) retained_import_rows,
 (SELECT count(*) FROM public.sales_imports q WHERE q.id=a.import_id) import_matches
 FROM a LEFT JOIN public.sales_imports i ON i.id=a.import_id
), classified AS (
 SELECT CASE
 WHEN (SELECT count(*) FROM k)<>1 THEN 'HOLD_DIRECTORY'
 -- Even deleted, invalid, or tombstoned snapshot rows belong to the strict
 -- certified iiko path. They must never fall back to this file review.
 WHEN EXISTS(SELECT FROM public.sales_iiko_snapshots s WHERE s.restaurant_key=(SELECT key FROM k)
  AND s.sale_date=:'approved_day'::date) THEN 'HOLD_SNAPSHOT_PRESENT'
 WHEN NOT coalesce(n>0 AND n=nonnull AND n=distinct_ids AND n=valid_hours AND n=nonnull_imports
  AND imports=1 AND amount>0 AND amount=:'expected_total'::numeric AND groups=:'expected_groups'::int,false)
 THEN 'HOLD_AGGREGATE'
 -- Direct import link is the row import_id, not a LEFT JOIN via missing snapshot.
 WHEN import_matches<>1 OR NOT coalesce(status='completed' AND rows_count>=retained_import_rows
  AND retained_import_rows>=n AND processed_at>=(((:'approved_day'::date+1)::timestamp) AT TIME ZONE 'Europe/Moscow')
  AND processed_at<=:'archive_at'::timestamptz,false)
 THEN 'HISTORICAL_MATCH_SOURCE_UNPROVEN'
 WHEN filename='Автоимпорт iikoCloud' AND file_path='' THEN 'HISTORICAL_MATCH_UNLINKED_AUTO'
 -- Filename/path convention is only metadata, never evidence of bytes.
 WHEN lower(filename) ~ '\.(xlsx|csv)$'
  AND file_path ~ '/[0-9]{8}_[0-9]{6}_[a-f0-9]{8}\.(xlsx|csv)$'
  AND lower(right(filename,strpos(reverse(filename),'.')-1))=right(file_path,strpos(reverse(file_path),'.')-1)
 THEN 'HISTORICAL_MATCH_FILE_METADATA_ONLY'
 ELSE 'HISTORICAL_MATCH_SOURCE_UNPROVEN' END AS state,
 file_path
 FROM evidence
)
SELECT CASE WHEN state='HISTORICAL_MATCH_FILE_METADATA_ONLY' AND :'include_evidence'='true'
 AND file_path=:'expected_db_path' THEN state||'|'||(SELECT h FROM digest)
 ELSE state END
FROM classified;
ROLLBACK;
