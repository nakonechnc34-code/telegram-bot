-- One-date Sales dispatch receipt reconciliation: isolated PG17 candidate ONLY.
-- Defaults to READ ONLY dry-run. No external send/API, no mutation on source.
-- Required: target_db=postgres, target_data_dir, target_db_oid, target_system_id,
-- independently verified from local protected cluster, plus day (Moscow YYYY-MM-DD), route, bucket (64 hex),
-- time1 through time5 (UTC HH:MM). Explicit -v mode=apply after dry-run and
-- owner approval only; all writers/workers/ingress MUST remain stopped.
\set ON_ERROR_STOP on
\if :{?mode}
\else
\set mode dry
\endif
SELECT :'mode'='apply' AS apply \gset
\if :apply
BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE;
\else
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\endif
SET LOCAL search_path=pg_catalog;
SET LOCAL row_security=off;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='3s';
SET LOCAL TimeZone='UTC';
SET LOCAL DateStyle='ISO, YMD';
SET LOCAL IntervalStyle='postgres';
SET LOCAL bytea_output='hex';
SET LOCAL extra_float_digits=3;
SET LOCAL lc_numeric='C';
SET LOCAL lc_monetary='C';
SELECT set_config('wokker_reconcile.mode',:'mode',true) AS zzmode,
 set_config('wokker_reconcile.target_db',:'target_db',true) AS zzdb,
 set_config('wokker_reconcile.target_data_dir',:'target_data_dir',true) AS zzdir,
 set_config('wokker_reconcile.target_db_oid',:'target_db_oid',true) AS zzoid,
 set_config('wokker_reconcile.target_system_id',:'target_system_id',true) AS zzsys,
 set_config('wokker_reconcile.day',:'day',true) AS zzday,
 set_config('wokker_reconcile.route',:'route',true) AS zzroute,
 set_config('wokker_reconcile.bucket',:'bucket',true) AS zzbucket,
 set_config('wokker_reconcile.times',jsonb_build_array(:'time1',:'time2',:'time3',:'time4',:'time5')::text,true) AS zztimes
\gset

DO $gate$
DECLARE
 m text:=current_setting('wokker_reconcile.mode');
 db text:=current_setting('wokker_reconcile.target_db');
 target_dir text:=current_setting('wokker_reconcile.target_data_dir');
 target_oid text:=current_setting('wokker_reconcile.target_db_oid');
 target_system_id text:=current_setting('wokker_reconcile.target_system_id');
 day_text text:=current_setting('wokker_reconcile.day');
 route_digest text:=current_setting('wokker_reconcile.route');
 bucket_digest text:=current_setting('wokker_reconcile.bucket');
 times_json jsonb:=current_setting('wokker_reconcile.times')::jsonb;
 d date;
 slots timestamptz[];
 expected public.sales_telegram_dispatches[];
 target_route record;
 num bigint;
 digest text;
 changed bigint;
BEGIN
 IF m NOT IN ('dry','apply')
 OR db<>'postgres' OR current_database()<>db
 OR current_setting('port')<>'55432' OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>''
 OR current_setting('unix_socket_directories')<>'/mnt/wokker-db-secure/socket'
 OR target_dir !~ '^/mnt/wokker-db-secure/[^[:space:]]+
 OR (current_setting('transaction_read_only')='on')<>(m='dry')
 OR day_text !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
 OR route_digest !~ '^[0-9a-f]{64}$' OR bucket_digest !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'HOLD identity or parameter'; END IF;
 IF (SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute
 WHERE attrelid='public.sales_telegram_dispatches'::regclass
 AND attnum>0 AND NOT attisdropped)
 IS DISTINCT FROM ARRAY['chat_id','topic_id','scheduled_at','territory_id','state']::text[]
 THEN RAISE EXCEPTION 'HOLD unexpected dispatch schema'; END IF;
 IF EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.sales_telegram_dispatches'::regclass
 AND NOT tgisinternal)
 OR EXISTS(SELECT 1 FROM pg_rewrite WHERE ev_class='public.sales_telegram_dispatches'::regclass)
 THEN RAISE EXCEPTION 'HOLD dispatch table trigger or rule'; END IF;
 d:=day_text::date;
 IF jsonb_array_length(times_json)<>5 OR EXISTS(
 SELECT 1 FROM jsonb_array_elements_text(times_json) AS h(v)
 WHERE v !~ '^([01][0-9]|2[0-3]):[0-5][0-9]$')
 THEN RAISE EXCEPTION 'HOLD slot format'; END IF;
 SELECT array_agg((d+v::time) AT TIME ZONE 'UTC' ORDER BY v)
 INTO slots FROM jsonb_array_elements_text(times_json) AS h(v);
 IF (SELECT count(DISTINCT ts) FROM unnest(slots) AS u(ts))<>5
 OR EXISTS(SELECT 1 FROM unnest(slots) AS u(ts)
 WHERE (ts AT TIME ZONE 'Europe/Moscow')::date<>d)
 THEN RAISE EXCEPTION 'HOLD duplicate or out-of-day slot'; END IF;
 -- Lock only in apply. No application/service runs during either phase.
 IF m='apply' THEN
  LOCK TABLE public.sales_telegram_dispatches IN SHARE ROW EXCLUSIVE MODE;
 END IF;
 SELECT count(*) INTO num FROM (
 SELECT DISTINCT chat_id,topic_id,territory_id FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest
 ) q;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD route identity not unique'; END IF;
 SELECT DISTINCT chat_id,topic_id,territory_id INTO STRICT target_route
 FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest;
 SELECT array_agg(ROW(target_route.chat_id,target_route.topic_id,ts,target_route.territory_id,'sent')::public.sales_telegram_dispatches ORDER BY ts)
 INTO expected FROM unnest(slots) AS u(ts);
 -- Prove all five reconstructed rows exactly equal frozen independent source.
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(e::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(e::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM unnest(expected) e;
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest
 THEN RAISE EXCEPTION 'HOLD reconstructed source digest mismatch'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target day not exact subset'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON t::text=e::text;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target row mismatch'; END IF;
 -- Reject mismatches on either UNIQUE key anywhere, not just the day bucket.
 IF EXISTS(SELECT 1 FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON (t.chat_id,t.topic_id,t.scheduled_at)=(e.chat_id,e.topic_id,e.scheduled_at)
 OR (t.territory_id,t.scheduled_at)=(e.territory_id,e.scheduled_at)
 WHERE t::text IS DISTINCT FROM e::text)
 THEN RAISE EXCEPTION 'HOLD dispatch key conflict'; END IF;
 IF m='dry' THEN
  RAISE NOTICE 'DISPATCH_DRY_OK existing=1 missing=4 source_digest_match=1 NO_WRITE';
  RETURN;
 END IF;
 INSERT INTO public.sales_telegram_dispatches(chat_id,topic_id,scheduled_at,territory_id,state)
 SELECT e.chat_id,e.topic_id,e.scheduled_at,e.territory_id,e.state FROM unnest(expected) e
 WHERE NOT EXISTS (SELECT 1 FROM public.sales_telegram_dispatches t WHERE t::text=e::text);
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>4 THEN RAISE EXCEPTION 'HOLD wrong insert count'; END IF;
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(t::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(t::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d AND t.state='sent';
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest OR
 (SELECT count(*) FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d)<>5
 THEN RAISE EXCEPTION 'HOLD post-insert digest'; END IF;
 RAISE NOTICE 'DISPATCH_INTERNAL_CHECK_OK inserted=4 count=5';
END $gate$;
\if :apply
COMMIT;
\echo DISPATCH_COMMIT_OK
\else
ROLLBACK;
\echo DISPATCH_DRY_ROLLBACK_OK
\endif

 OR current_setting('data_directory')<>target_dir
 OR target_oid !~ '^[1-9][0-9]{0,9}
 OR (current_setting('transaction_read_only')='on')<>(m='dry')
 OR day_text !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
 OR route_digest !~ '^[0-9a-f]{64}$' OR bucket_digest !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'HOLD identity or parameter'; END IF;
 IF (SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute
 WHERE attrelid='public.sales_telegram_dispatches'::regclass
 AND attnum>0 AND NOT attisdropped)
 IS DISTINCT FROM ARRAY['chat_id','topic_id','scheduled_at','territory_id','state']::text[]
 THEN RAISE EXCEPTION 'HOLD unexpected dispatch schema'; END IF;
 IF EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.sales_telegram_dispatches'::regclass
 AND NOT tgisinternal)
 OR EXISTS(SELECT 1 FROM pg_rewrite WHERE ev_class='public.sales_telegram_dispatches'::regclass)
 THEN RAISE EXCEPTION 'HOLD dispatch table trigger or rule'; END IF;
 d:=day_text::date;
 IF jsonb_array_length(times_json)<>5 OR EXISTS(
 SELECT 1 FROM jsonb_array_elements_text(times_json) AS h(v)
 WHERE v !~ '^([01][0-9]|2[0-3]):[0-5][0-9]$')
 THEN RAISE EXCEPTION 'HOLD slot format'; END IF;
 SELECT array_agg((d+v::time) AT TIME ZONE 'UTC' ORDER BY v)
 INTO slots FROM jsonb_array_elements_text(times_json) AS h(v);
 IF (SELECT count(DISTINCT ts) FROM unnest(slots) AS u(ts))<>5
 OR EXISTS(SELECT 1 FROM unnest(slots) AS u(ts)
 WHERE (ts AT TIME ZONE 'Europe/Moscow')::date<>d)
 THEN RAISE EXCEPTION 'HOLD duplicate or out-of-day slot'; END IF;
 -- Lock only in apply. No application/service runs during either phase.
 IF m='apply' THEN
  LOCK TABLE public.sales_telegram_dispatches IN SHARE ROW EXCLUSIVE MODE;
 END IF;
 SELECT count(*) INTO num FROM (
 SELECT DISTINCT chat_id,topic_id,territory_id FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest
 ) q;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD route identity not unique'; END IF;
 SELECT DISTINCT chat_id,topic_id,territory_id INTO STRICT target_route
 FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest;
 SELECT array_agg(ROW(target_route.chat_id,target_route.topic_id,ts,target_route.territory_id,'sent')::public.sales_telegram_dispatches ORDER BY ts)
 INTO expected FROM unnest(slots) AS u(ts);
 -- Prove all five reconstructed rows exactly equal frozen independent source.
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(e::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(e::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM unnest(expected) e;
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest
 THEN RAISE EXCEPTION 'HOLD reconstructed source digest mismatch'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target day not exact subset'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON t::text=e::text;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target row mismatch'; END IF;
 -- Reject mismatches on either UNIQUE key anywhere, not just the day bucket.
 IF EXISTS(SELECT 1 FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON (t.chat_id,t.topic_id,t.scheduled_at)=(e.chat_id,e.topic_id,e.scheduled_at)
 OR (t.territory_id,t.scheduled_at)=(e.territory_id,e.scheduled_at)
 WHERE t::text IS DISTINCT FROM e::text)
 THEN RAISE EXCEPTION 'HOLD dispatch key conflict'; END IF;
 IF m='dry' THEN
  RAISE NOTICE 'DISPATCH_DRY_OK existing=1 missing=4 source_digest_match=1 NO_WRITE';
  RETURN;
 END IF;
 INSERT INTO public.sales_telegram_dispatches(chat_id,topic_id,scheduled_at,territory_id,state)
 SELECT e.chat_id,e.topic_id,e.scheduled_at,e.territory_id,e.state FROM unnest(expected) e
 WHERE NOT EXISTS (SELECT 1 FROM public.sales_telegram_dispatches t WHERE t::text=e::text);
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>4 THEN RAISE EXCEPTION 'HOLD wrong insert count'; END IF;
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(t::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(t::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d AND t.state='sent';
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest OR
 (SELECT count(*) FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d)<>5
 THEN RAISE EXCEPTION 'HOLD post-insert digest'; END IF;
 RAISE NOTICE 'DISPATCH_INTERNAL_CHECK_OK inserted=4 count=5';
END $gate$;
\if :apply
COMMIT;
\echo DISPATCH_COMMIT_OK
\else
ROLLBACK;
\echo DISPATCH_DRY_ROLLBACK_OK
\endif

 OR (SELECT oid::text FROM pg_database WHERE datname=current_database()) IS DISTINCT FROM target_oid
 OR target_system_id !~ '^[1-9][0-9]{0,19}
 OR (current_setting('transaction_read_only')='on')<>(m='dry')
 OR day_text !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
 OR route_digest !~ '^[0-9a-f]{64}$' OR bucket_digest !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'HOLD identity or parameter'; END IF;
 IF (SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute
 WHERE attrelid='public.sales_telegram_dispatches'::regclass
 AND attnum>0 AND NOT attisdropped)
 IS DISTINCT FROM ARRAY['chat_id','topic_id','scheduled_at','territory_id','state']::text[]
 THEN RAISE EXCEPTION 'HOLD unexpected dispatch schema'; END IF;
 IF EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.sales_telegram_dispatches'::regclass
 AND NOT tgisinternal)
 OR EXISTS(SELECT 1 FROM pg_rewrite WHERE ev_class='public.sales_telegram_dispatches'::regclass)
 THEN RAISE EXCEPTION 'HOLD dispatch table trigger or rule'; END IF;
 d:=day_text::date;
 IF jsonb_array_length(times_json)<>5 OR EXISTS(
 SELECT 1 FROM jsonb_array_elements_text(times_json) AS h(v)
 WHERE v !~ '^([01][0-9]|2[0-3]):[0-5][0-9]$')
 THEN RAISE EXCEPTION 'HOLD slot format'; END IF;
 SELECT array_agg((d+v::time) AT TIME ZONE 'UTC' ORDER BY v)
 INTO slots FROM jsonb_array_elements_text(times_json) AS h(v);
 IF (SELECT count(DISTINCT ts) FROM unnest(slots) AS u(ts))<>5
 OR EXISTS(SELECT 1 FROM unnest(slots) AS u(ts)
 WHERE (ts AT TIME ZONE 'Europe/Moscow')::date<>d)
 THEN RAISE EXCEPTION 'HOLD duplicate or out-of-day slot'; END IF;
 -- Lock only in apply. No application/service runs during either phase.
 IF m='apply' THEN
  LOCK TABLE public.sales_telegram_dispatches IN SHARE ROW EXCLUSIVE MODE;
 END IF;
 SELECT count(*) INTO num FROM (
 SELECT DISTINCT chat_id,topic_id,territory_id FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest
 ) q;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD route identity not unique'; END IF;
 SELECT DISTINCT chat_id,topic_id,territory_id INTO STRICT target_route
 FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest;
 SELECT array_agg(ROW(target_route.chat_id,target_route.topic_id,ts,target_route.territory_id,'sent')::public.sales_telegram_dispatches ORDER BY ts)
 INTO expected FROM unnest(slots) AS u(ts);
 -- Prove all five reconstructed rows exactly equal frozen independent source.
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(e::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(e::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM unnest(expected) e;
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest
 THEN RAISE EXCEPTION 'HOLD reconstructed source digest mismatch'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target day not exact subset'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON t::text=e::text;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target row mismatch'; END IF;
 -- Reject mismatches on either UNIQUE key anywhere, not just the day bucket.
 IF EXISTS(SELECT 1 FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON (t.chat_id,t.topic_id,t.scheduled_at)=(e.chat_id,e.topic_id,e.scheduled_at)
 OR (t.territory_id,t.scheduled_at)=(e.territory_id,e.scheduled_at)
 WHERE t::text IS DISTINCT FROM e::text)
 THEN RAISE EXCEPTION 'HOLD dispatch key conflict'; END IF;
 IF m='dry' THEN
  RAISE NOTICE 'DISPATCH_DRY_OK existing=1 missing=4 source_digest_match=1 NO_WRITE';
  RETURN;
 END IF;
 INSERT INTO public.sales_telegram_dispatches(chat_id,topic_id,scheduled_at,territory_id,state)
 SELECT e.chat_id,e.topic_id,e.scheduled_at,e.territory_id,e.state FROM unnest(expected) e
 WHERE NOT EXISTS (SELECT 1 FROM public.sales_telegram_dispatches t WHERE t::text=e::text);
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>4 THEN RAISE EXCEPTION 'HOLD wrong insert count'; END IF;
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(t::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(t::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d AND t.state='sent';
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest OR
 (SELECT count(*) FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d)<>5
 THEN RAISE EXCEPTION 'HOLD post-insert digest'; END IF;
 RAISE NOTICE 'DISPATCH_INTERNAL_CHECK_OK inserted=4 count=5';
END $gate$;
\if :apply
COMMIT;
\echo DISPATCH_COMMIT_OK
\else
ROLLBACK;
\echo DISPATCH_DRY_ROLLBACK_OK
\endif

 OR (SELECT system_identifier::text FROM pg_control_system()) IS DISTINCT FROM target_system_id
 OR current_setting('server_version_num')::int<>170012
 OR (current_setting('transaction_read_only')='on')<>(m='dry')
 OR day_text !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
 OR route_digest !~ '^[0-9a-f]{64}$' OR bucket_digest !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'HOLD identity or parameter'; END IF;
 IF (SELECT array_agg(attname::text ORDER BY attnum) FROM pg_attribute
 WHERE attrelid='public.sales_telegram_dispatches'::regclass
 AND attnum>0 AND NOT attisdropped)
 IS DISTINCT FROM ARRAY['chat_id','topic_id','scheduled_at','territory_id','state']::text[]
 THEN RAISE EXCEPTION 'HOLD unexpected dispatch schema'; END IF;
 IF EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.sales_telegram_dispatches'::regclass
 AND NOT tgisinternal)
 OR EXISTS(SELECT 1 FROM pg_rewrite WHERE ev_class='public.sales_telegram_dispatches'::regclass)
 THEN RAISE EXCEPTION 'HOLD dispatch table trigger or rule'; END IF;
 d:=day_text::date;
 IF jsonb_array_length(times_json)<>5 OR EXISTS(
 SELECT 1 FROM jsonb_array_elements_text(times_json) AS h(v)
 WHERE v !~ '^([01][0-9]|2[0-3]):[0-5][0-9]$')
 THEN RAISE EXCEPTION 'HOLD slot format'; END IF;
 SELECT array_agg((d+v::time) AT TIME ZONE 'UTC' ORDER BY v)
 INTO slots FROM jsonb_array_elements_text(times_json) AS h(v);
 IF (SELECT count(DISTINCT ts) FROM unnest(slots) AS u(ts))<>5
 OR EXISTS(SELECT 1 FROM unnest(slots) AS u(ts)
 WHERE (ts AT TIME ZONE 'Europe/Moscow')::date<>d)
 THEN RAISE EXCEPTION 'HOLD duplicate or out-of-day slot'; END IF;
 -- Lock only in apply. No application/service runs during either phase.
 IF m='apply' THEN
  LOCK TABLE public.sales_telegram_dispatches IN SHARE ROW EXCLUSIVE MODE;
 END IF;
 SELECT count(*) INTO num FROM (
 SELECT DISTINCT chat_id,topic_id,territory_id FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest
 ) q;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD route identity not unique'; END IF;
 SELECT DISTINCT chat_id,topic_id,territory_id INTO STRICT target_route
 FROM public.sales_telegram_dispatches t
 WHERE encode(sha256(convert_to(jsonb_build_array(t.chat_id,t.topic_id,t.territory_id)::text,'UTF8')),'hex')=route_digest;
 SELECT array_agg(ROW(target_route.chat_id,target_route.topic_id,ts,target_route.territory_id,'sent')::public.sales_telegram_dispatches ORDER BY ts)
 INTO expected FROM unnest(slots) AS u(ts);
 -- Prove all five reconstructed rows exactly equal frozen independent source.
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(e::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(e::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM unnest(expected) e;
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest
 THEN RAISE EXCEPTION 'HOLD reconstructed source digest mismatch'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target day not exact subset'; END IF;
 SELECT count(*) INTO num FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON t::text=e::text;
 IF num<>1 THEN RAISE EXCEPTION 'HOLD target row mismatch'; END IF;
 -- Reject mismatches on either UNIQUE key anywhere, not just the day bucket.
 IF EXISTS(SELECT 1 FROM public.sales_telegram_dispatches t JOIN unnest(expected) e
 ON (t.chat_id,t.topic_id,t.scheduled_at)=(e.chat_id,e.topic_id,e.scheduled_at)
 OR (t.territory_id,t.scheduled_at)=(e.territory_id,e.scheduled_at)
 WHERE t::text IS DISTINCT FROM e::text)
 THEN RAISE EXCEPTION 'HOLD dispatch key conflict'; END IF;
 IF m='dry' THEN
  RAISE NOTICE 'DISPATCH_DRY_OK existing=1 missing=4 source_digest_match=1 NO_WRITE';
  RETURN;
 END IF;
 INSERT INTO public.sales_telegram_dispatches(chat_id,topic_id,scheduled_at,territory_id,state)
 SELECT e.chat_id,e.topic_id,e.scheduled_at,e.territory_id,e.state FROM unnest(expected) e
 WHERE NOT EXISTS (SELECT 1 FROM public.sales_telegram_dispatches t WHERE t::text=e::text);
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed<>4 THEN RAISE EXCEPTION 'HOLD wrong insert count'; END IF;
 SELECT count(*),encode(sha256(string_agg(sha256(convert_to(t::text,'UTF8')),''::bytea
 ORDER BY encode(sha256(convert_to(t::text,'UTF8')),'hex') COLLATE "C")),'hex')
 INTO num,digest FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d AND t.state='sent';
 IF num<>5 OR digest IS DISTINCT FROM bucket_digest OR
 (SELECT count(*) FROM public.sales_telegram_dispatches t
 WHERE (t.scheduled_at AT TIME ZONE 'Europe/Moscow')::date=d)<>5
 THEN RAISE EXCEPTION 'HOLD post-insert digest'; END IF;
 RAISE NOTICE 'DISPATCH_INTERNAL_CHECK_OK inserted=4 count=5';
END $gate$;
\if :apply
COMMIT;
\echo DISPATCH_COMMIT_OK
\else
ROLLBACK;
\echo DISPATCH_DRY_ROLLBACK_OK
\endif
