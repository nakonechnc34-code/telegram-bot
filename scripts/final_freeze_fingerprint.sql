-- Read-only FINAL FREEZE fingerprint, PG17. No credentials, writes, dumps, or raw row results.
-- Use only after writers and nextval are frozen and source identity/catalog reviewed.
-- psql -X -qAt -v ON_ERROR_STOP=1 -f final_freeze_fingerprint.sql
-- Optional: -v focus=public:sales (output only that group's table/sequence digests).
-- Preserve local output privately. This is data parity, not ACL/role/file proof.
\set ON_ERROR_STOP on
\if :{?focus}
\else
\set focus ''
\endif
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

WITH n AS MATERIALIZED (
 SELECT oid,nspname FROM pg_namespace WHERE nspname IN
 ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan',
  'wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector',
  'wokker_yandex_health','wokker_yandex_ratings')
), inventory AS MATERIALIZED (
 SELECT n.nspname AS sch,c.relname AS rel,c.relkind,
 CASE WHEN n.nspname='public' THEN n.nspname||':'||split_part(c.relname,'_',1)
 ELSE n.nspname::text END AS grp
 FROM pg_class c JOIN n ON c.relnamespace=n.oid WHERE c.relkind IN ('r','S')
), r AS MATERIALIZED (
 SELECT * FROM inventory WHERE :'focus'='' OR grp=:'focus'
), d AS MATERIALIZED (
 SELECT r.sch,r.rel,r.relkind,r.grp,x.n,x.h
 FROM r CROSS JOIN LATERAL XMLTABLE('/table/row' PASSING
 query_to_xml(CASE WHEN r.relkind='r' THEN format(
 $q$SELECT count(*) AS n,CASE WHEN count(*)<=500000 THEN
 encode(sha256(coalesce(string_agg(decode(h,'hex'),''::bytea ORDER BY h COLLATE "C"),''::bytea)),'hex')
 ELSE 'HOLD_CAP' END AS h
 FROM (SELECT encode(sha256(convert_to(t::text,'UTF8')),'hex') h
 FROM ONLY %I.%I t LIMIT 500001) z$q$,r.sch,r.rel)
 ELSE format($q$SELECT 1::bigint AS n,
 encode(sha256(convert_to(jsonb_build_array(last_value,is_called)::text,'UTF8')),'hex') AS h
 FROM %I.%I$q$,r.sch,r.rel) END,true,false,'')
 COLUMNS n bigint PATH 'n',h text PATH 'h') x
), gate AS MATERIALIZED (
 SELECT current_setting('server_version_num')::integer BETWEEN 170000 AND 179999
 AND (SELECT count(*) FROM n)=9
 AND NOT EXISTS(SELECT 1 FROM pg_class c JOIN n ON c.relnamespace=n.oid
 WHERE c.relkind NOT IN ('r','S','i'))
 AND (SELECT count(*) FROM d)=(SELECT count(*) FROM r)
 AND EXISTS(SELECT 1 FROM r)
 AND NOT EXISTS(SELECT 1 FROM d WHERE h !~ '^[0-9a-f]{64}$' OR h IS NULL OR n IS NULL)
 AS ok
)
SELECT line FROM (
 SELECT 0 AS k,''::text AS name,
 CASE WHEN ok THEN 'FINGERPRINT_OK' ELSE 'FINGERPRINT_HOLD' END ||
 '|schemas='||(SELECT count(*) FROM n)||'|tables='||
 (SELECT count(*) FROM inventory WHERE relkind='r')||'|sequences='||
 (SELECT count(*) FROM inventory WHERE relkind='S')||'|groups='||
 (SELECT count(DISTINCT grp) FROM inventory)||'|digested='||
 (SELECT count(*) FROM d)||'|hold='||
 (SELECT count(*) FROM d WHERE h !~ '^[0-9a-f]{64}$' OR h IS NULL OR n IS NULL)
 AS line FROM gate
 UNION ALL
 SELECT 1,grp,grp||'|'||count(*)||'|'||
 encode(sha256(convert_to(string_agg(rel||'|'||relkind::text||'|'||n||'|'||h,E'\n'
 ORDER BY rel COLLATE "C",relkind),'UTF8')),'hex')
 FROM d CROSS JOIN gate WHERE ok AND :'focus'='' GROUP BY grp
 UNION ALL
 SELECT 1,rel||'|'||relkind::text,sch||'|'||rel||'|'||relkind::text||'|'||n||'|'||h
 FROM d CROSS JOIN gate WHERE ok AND :'focus'<>''
) output ORDER BY k,name COLLATE "C";
ROLLBACK;
