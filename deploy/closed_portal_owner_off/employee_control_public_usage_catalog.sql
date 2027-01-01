-- READ ONLY. Catalog-only review of the single inherited PUBLIC USAGE candidate.
-- No data rows, definitions, credentials, changes or permission grants.
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
WITH public_schema AS (
 SELECT n.oid,n.nspname,a.privilege_type,a.is_grantable
 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) a
 WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND a.grantee=0
), reachable AS (
 SELECT p.oid,n.nspname,p.proname,pg_get_function_identity_arguments(p.oid) AS identity_args,
 p.prokind,l.lanname,p.prosecdef,p.proconfig,p.prorettype,
 EXISTS(SELECT 1 FROM pg_depend d WHERE d.classid='pg_proc'::regclass AND d.objid=p.oid AND d.refclassid='pg_extension'::regclass) AS extension
 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_language l ON l.oid=p.prolang
 WHERE (n.nspname='public' OR (n.nspname='pg_catalog' AND p.oid>=16384))
 AND EXISTS(SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
), classified AS (
 SELECT *, CASE WHEN nspname='public' AND prokind='f' AND lanname IN ('sql','plpgsql')
 AND NOT prosecdef AND proconfig IS NULL AND NOT extension AND prorettype IN ('trigger'::regtype,'event_trigger'::regtype)
 THEN 'TRIGGER_ONLY' ELSE 'REVIEW_CALLABLE_OR_PRIVILEGED' END AS risk
 FROM reachable
)
SELECT 'PUBLIC_SCHEMA' AS kind,nspname,privilege_type,is_grantable::text,NULL,NULL,NULL,NULL,NULL FROM public_schema
UNION ALL
SELECT 'ROUTINE',nspname,proname,identity_args,prokind::text,lanname,
 CASE WHEN prosecdef THEN 'DEFINER' ELSE 'INVOKER' END,risk,encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex')
 FROM classified WHERE prokind IN ('f','p','w')
ORDER BY 1,2,3,4;
-- Aggregate routines not compatible with safe function-definition output are HOLD.
SELECT 'PUBLIC_AGGREGATE_HOLD',count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE (n.nspname='public' OR (n.nspname='pg_catalog' AND p.oid>=16384)) AND p.prokind='a'
 AND EXISTS(SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE');
SELECT 'PUBLIC_SCHEMA_EXTRA_SURFACE',
 (SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
  WHERE n.nspname='public' AND NOT (t.typtype='c' AND t.typrelid<>0 OR t.typelem<>0 AND EXISTS(SELECT 1 FROM pg_type e WHERE e.oid=t.typelem AND e.typarray=t.oid))) AS standalone_type_count,
 (SELECT count(*) FROM pg_operator o JOIN pg_namespace n ON n.oid=o.oprnamespace WHERE n.nspname='public') AS operator_count,
 (SELECT count(*) FROM pg_cast c JOIN pg_type t ON t.oid=c.castsource OR t.oid=c.casttarget JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='public') AS cast_count,
 (SELECT count(*) FROM pg_foreign_server f CROSS JOIN LATERAL aclexplode(COALESCE(f.srvacl,acldefault('S',f.srvowner))) a WHERE a.grantee=0) AS foreign_server_public_acl,
 (SELECT count(*) FROM pg_foreign_data_wrapper f CROSS JOIN LATERAL aclexplode(COALESCE(f.fdwacl,acldefault('F',f.fdwowner))) a WHERE a.grantee=0) AS fdw_public_acl;
WITH public_schema AS (
 SELECT n.nspname,a.privilege_type,a.is_grantable
 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) a
 WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND a.grantee=0
), reachable AS (
 SELECT p.oid,n.nspname,p.proname,pg_get_function_identity_arguments(p.oid) AS args,
 p.prokind,l.lanname,p.prosecdef,p.proconfig,p.prorettype,p.provolatile,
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
 CASE WHEN prokind IN ('f','p','w') THEN encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex') ELSE '' END AS definition_sha
 FROM reachable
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
SELECT schema_ok AND unsafe=0 AND extra_count=0 AS surface_ok,
 schema_ok,unsafe,callable,routine_count,routine_digest,extra_count FROM review;
ROLLBACK;
