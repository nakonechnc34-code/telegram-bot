-- Synthetic PG17 only: output table boundaries and sorted SHA256 row hashes.
-- No raw row values, no hash output saved by the shell. Hash streams are private.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL row_security = off;
SET LOCAL statement_timeout = '60s';
SET LOCAL TimeZone = 'UTC';
SET LOCAL DateStyle = 'ISO, YMD';
SET LOCAL IntervalStyle = 'postgres';
SET LOCAL bytea_output = 'hex';
SET LOCAL extra_float_digits = 3;
SET LOCAL lc_numeric = 'C';
SET LOCAL lc_monetary = 'C';
DO $guard$
BEGIN
 IF current_database() NOT IN ('postgres','wokker_restore_fixture')
    OR current_setting('server_version_num')::integer <> 170012
    OR (SELECT count(*) FROM pg_namespace WHERE nspname IN
    ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan',
     'wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector',
     'wokker_yandex_health','wokker_yandex_ratings')) <> 9
 THEN RAISE EXCEPTION 'fixture identity mismatch'; END IF;
 IF EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname IN ('public','wokker_push_policy','wokker_push_runtime',
 'wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl',
 'wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')
 AND c.relkind NOT IN ('r','i','S'))
 THEN RAISE EXCEPTION 'unsupported fixture relation'; END IF;
END $guard$;
-- Composite output preserves SQL NULL, array bounds and JSON text; only supported
-- fixture types are qualified. Integer/date/float format GUCs are fixed above.
SELECT format('SELECT json_build_array(''table'', %L, %L)::text', nspname, relname),
       format('SELECT json_build_array(''row'', h)::text FROM (SELECT encode(sha256(convert_to(t::text,''UTF8'')),''hex'') AS h FROM ONLY %I.%I AS t) q ORDER BY h COLLATE "C"', nspname, relname),
       'SELECT json_build_array(''end'')::text'
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE relkind='r' AND nspname IN ('public','wokker_push_policy','wokker_push_runtime',
'wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector',
'wokker_yandex_health','wokker_yandex_ratings')
ORDER BY nspname COLLATE "C", relname COLLATE "C"
\gexec
ROLLBACK;
