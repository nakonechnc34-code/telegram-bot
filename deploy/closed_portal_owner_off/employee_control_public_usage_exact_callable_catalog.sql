-- READ ONLY. Exact four known SQL routine source-body hashes; no function bodies or business data.
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
WITH public_schema AS (
 SELECT n.nspname,a.privilege_type,a.is_grantable
 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) a
 WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND a.grantee=0
), reachable AS (
 SELECT p.oid,n.nspname,p.proname,pg_get_function_identity_arguments(p.oid) AS args,
 p.prokind,l.lanname,p.prosecdef,p.proconfig,p.prorettype,p.provolatile,p.prosrc,
 EXISTS(SELECT 1 FROM pg_depend d WHERE d.classid='pg_proc'::regclass AND d.objid=p.oid AND d.refclassid='pg_extension'::regclass) AS extension
 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_language l ON l.oid=p.prolang
 WHERE (n.nspname='public' OR (n.nspname='pg_catalog' AND p.oid>=16384))
 AND EXISTS(SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
), classified AS (
 SELECT *, CASE WHEN nspname='public' AND prokind='f' AND lanname IN ('sql','plpgsql')
 AND NOT prosecdef AND proconfig IS NULL AND NOT extension
 AND (prorettype IN ('trigger'::regtype,'event_trigger'::regtype) OR provolatile IN ('s','i'))
 THEN 0 ELSE 1 END AS unsafe,
 CASE WHEN prorettype IN ('trigger'::regtype,'event_trigger'::regtype) THEN 0 ELSE 1 END AS callable,
 encode(sha256(convert_to(prosrc,'UTF8')),'hex') AS body_sha,
 CASE WHEN prokind IN ('f','p','w') THEN encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex') ELSE '' END AS definition_sha
 FROM reachable
), expected(name,args,volatility,body_sha) AS (VALUES
 ('control_email_recipients','c public.control_checks, again boolean','s','ecf747e505beca356678e720f368310d6fe623947a73eacf8e8ec04b1ef65cd6'),
 ('control_guest_evidence_public','c public.control_checks','s','2787194074672578ec60940d5c854212af33d09ddb29b1e6bc1a7e829fd8c834'),
 ('wokker_medbook_flagged_policy_v1','','i','2fb8df147716589d768e113780faac103ca05619fad609a3924404bad7894f1c'),
 ('wokker_specialist_position','value text','i','7a1eec002758cdd9ccf3aedd975d8dfac6fd5a7cd3ef5dcdf9c280d3b7eba626')
), exact AS (
 SELECT (SELECT count(*) FROM classified WHERE callable=1)=4
 AND (SELECT count(*) FROM classified c JOIN expected e ON c.proname=e.name AND c.args=e.args
  AND c.provolatile::text=e.volatility AND c.body_sha=e.body_sha WHERE callable=1 AND c.unsafe=0 AND c.lanname='sql')=4 AS exact_callable_ok
), extras AS (
 SELECT
 (SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
  WHERE n.nspname='public' AND NOT (t.typtype='c' AND t.typrelid<>0 OR t.typelem<>0 AND EXISTS(SELECT 1 FROM pg_type e WHERE e.oid=t.typelem AND e.typarray=t.oid))) AS standalone_types,
 (SELECT count(*) FROM pg_operator o JOIN pg_namespace n ON n.oid=o.oprnamespace WHERE n.nspname='public') AS operators,
 (SELECT count(*) FROM pg_cast c JOIN pg_type t ON t.oid=c.castsource OR t.oid=c.casttarget JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public') AS casts,
 (SELECT count(*) FROM pg_foreign_server f CROSS JOIN LATERAL aclexplode(COALESCE(f.srvacl,acldefault('S',f.srvowner))) a WHERE a.grantee=0) AS server_acl,
 (SELECT count(*) FROM pg_foreign_data_wrapper f CROSS JOIN LATERAL aclexplode(COALESCE(f.fdwacl,acldefault('F',f.fdwowner))) a WHERE a.grantee=0) AS fdw_acl
), review AS (
 SELECT
 ((SELECT count(*) FROM public_schema)=1 AND EXISTS(SELECT 1 FROM public_schema WHERE nspname='public' AND privilege_type='USAGE' AND NOT is_grantable)) AS schema_ok,
 COALESCE((SELECT sum(unsafe) FROM classified),0) AS unsafe,
 COALESCE((SELECT sum(callable) FROM classified),0) AS callable,
 (SELECT count(*) FROM classified) AS routine_count,
 encode(sha256(convert_to(COALESCE((SELECT jsonb_agg(jsonb_build_array(nspname,proname,args,prokind,lanname,prosecdef,provolatile,proconfig,extension,definition_sha) ORDER BY nspname,proname,args) FROM classified),'[]'::jsonb)::text,'UTF8')),'hex') AS routine_digest,
 standalone_types+operators+casts+server_acl+fdw_acl AS extra_count FROM extras
)
SELECT schema_ok AND unsafe=0 AND extra_count=0 AND exact_callable_ok AS surface_ok,
 schema_ok,unsafe,callable,routine_count,routine_digest,extra_count,exact_callable_ok FROM review,exact;
ROLLBACK;
