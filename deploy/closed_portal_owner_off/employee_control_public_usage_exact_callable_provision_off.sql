-- Deliberately separate source-only provision script; never called by startup.
-- Required: explicit approved variable, expected target identity and catalog OK.
\set ON_ERROR_STOP on
\if :{?control_apply}
\else
SELECT 1/0;
\endif
\if :{?expected_db_oid}
\else
SELECT 1/0;
\endif
\if :{?expected_sysid}
\else
SELECT 1/0;
\endif
\if :{?expected_public_digest}
\else
SELECT 1/0;
\endif
BEGIN;
SET LOCAL statement_timeout='10s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
SELECT :'control_apply'='CONTROL_EXACT_FOUR_CALLABLES_EXCEPTION_APPROVED'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_db_oid'
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_sysid'
 AND current_setting('server_version_num')::integer BETWEEN 170000 AND 179999
 AND session_user=current_user AND EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolsuper)
 AS identity_ok \gset
\if :identity_ok
\else
ROLLBACK;
SELECT 1/0;
\endif
WITH required(rel,col,typ) AS (VALUES
 ('restaurants','key','text'),('restaurants','name','text'),
 ('restaurants','territory_manager_id','bigint'),('restaurants','force_status','text'),
 ('control_checks','id','bigint'),('control_checks','restaurant_key','text'),
 ('control_checks','version_id','bigint'),('control_checks','guest_id','bigint'),
 ('control_checks','self_started_by','bigint'),('control_checks','rework_by','bigint'),
 ('control_checks','due_at','timestamp with time zone'),('control_checks','completed_at','timestamp with time zone'),
 ('control_checks','report_state','text'),('control_checks','score','numeric(5,2)'),
 ('control_checks','answers','jsonb'),('control_template_versions','id','bigint'),
 ('control_template_versions','definition','jsonb'),('control_check_photos','check_id','bigint'),
 ('control_check_photos','question_key','text')
), shape AS (
 SELECT count(*) FILTER(WHERE c.relkind='r' AND NOT c.relrowsecurity AND NOT c.relforcerowsecurity
   AND a.attnum>0 AND NOT a.attisdropped AND format_type(a.atttypid,a.atttypmod)=e.typ) AS matched
 FROM required e LEFT JOIN pg_namespace n ON n.nspname='public'
 LEFT JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=e.rel
 LEFT JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname=e.col
), public_acl AS (
 SELECT
 (SELECT count(*) FROM pg_namespace n CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) x
  WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND x.grantee=0 AND x.privilege_type IN ('USAGE','CREATE')) AS schema_count,
 (SELECT count(*) FROM pg_database d CROSS JOIN LATERAL aclexplode(COALESCE(d.datacl,acldefault('d',d.datdba))) x
  WHERE d.datname=current_database() AND x.grantee=0 AND x.privilege_type IN ('TEMPORARY','CREATE')) AS database_count,
 (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl,acldefault(CASE WHEN c.relkind='S' THEN 's'::"char" ELSE 'r'::"char" END,c.relowner))) x
  WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema'
    AND c.relkind IN ('r','p','v','m','f','S') AND x.grantee=0) AS relation_count,
 (SELECT count(*) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace
  CROSS JOIN LATERAL aclexplode(a.attacl) x
  WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND x.grantee=0 AND a.attnum>0 AND NOT a.attisdropped) AS column_count
), verdict AS (
 SELECT matched,schema_count,database_count,relation_count,column_count,
 (SELECT count(*) FROM pg_roles WHERE rolname IN ('wokker_control_read','wokker_control_read_owner')) AS roles,
 (SELECT count(*) FROM pg_namespace WHERE nspname='wokker_control_read_views') AS targets
 FROM shape,public_acl
)
SELECT CASE WHEN matched<>19 THEN 'HOLD_SOURCE_SHAPE'
 WHEN roles<>0 OR targets<>0 THEN 'HOLD_TARGET_ALREADY_EXISTS'
 WHEN schema_count<>1 OR database_count+relation_count+column_count<>0 THEN 'HOLD_PUBLIC_EXCEPTION_SHAPE'
 ELSE 'CONTROL_PROVISION_SHAPE_OK' END AS status,
 matched=19 AND schema_count=1 AND database_count+relation_count+column_count+roles+targets=0 AS shape_ok FROM verdict \gset
\if :shape_ok
\else
ROLLBACK;
\echo :status
SELECT 1/0;
\endif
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
SELECT schema_ok AND unsafe=0 AND extra_count=0 AND exact_callable_ok AND routine_digest=:'expected_public_digest' AS surface_ok,
 schema_ok,unsafe,callable,routine_count,routine_digest,extra_count,exact_callable_ok FROM review,exact \gset
\if :surface_ok
\else
ROLLBACK;
\echo HOLD_PUBLIC_ROUTINE_OR_SURFACE_DRIFT
SELECT 1/0;
\endif
LOCK TABLE public.restaurants,public.control_checks,public.control_template_versions,public.control_check_photos IN ACCESS SHARE MODE;
CREATE ROLE wokker_control_read_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
-- Still NOLOGIN; a separate exact HBA/peer identity proof and authorization are mandatory before enable.
CREATE ROLE wokker_control_read NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
CREATE SCHEMA wokker_control_read_views AUTHORIZATION wokker_control_read_owner;
GRANT USAGE ON SCHEMA public TO wokker_control_read_owner;
GRANT SELECT(key,name,territory_manager_id,force_status) ON public.restaurants TO wokker_control_read_owner;
GRANT SELECT(id,definition) ON public.control_template_versions TO wokker_control_read_owner;
GRANT SELECT(id,report_state,score,due_at,completed_at,restaurant_key,version_id,guest_id,self_started_by,rework_by,answers) ON public.control_checks TO wokker_control_read_owner;
GRANT SELECT(check_id,question_key) ON public.control_check_photos TO wokker_control_read_owner;
SET ROLE wokker_control_read_owner;
CREATE VIEW wokker_control_read_views.restaurants WITH (security_barrier=true,security_invoker=false) AS
 SELECT r.key,r.name,r.territory_manager_id,r.force_status FROM public.restaurants r
 WHERE lower(btrim(COALESCE(r.force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
 AND lower(btrim(r.key))<>'office' AND lower(btrim(r.name))<>'офис';
CREATE VIEW wokker_control_read_views.control_template_versions WITH (security_barrier=true,security_invoker=false) AS
 SELECT id,definition FROM public.control_template_versions WHERE definition->>'category' IN ('audit','checklist');
CREATE VIEW wokker_control_read_views.control_checks WITH (security_barrier=true,security_invoker=false) AS
 SELECT c.id,c.report_state,c.score,c.due_at,c.completed_at,c.restaurant_key,c.version_id,
 c.guest_id,c.self_started_by,c.rework_by,c.answers FROM public.control_checks c WHERE c.guest_id IS NULL
 AND EXISTS(SELECT 1 FROM wokker_control_read_views.control_template_versions v WHERE v.id=c.version_id)
 AND EXISTS(SELECT 1 FROM wokker_control_read_views.restaurants r WHERE r.key=c.restaurant_key);
CREATE VIEW wokker_control_read_views.control_check_photos WITH (security_barrier=true,security_invoker=false) AS
 SELECT p.check_id,p.question_key FROM public.control_check_photos p
 WHERE EXISTS(SELECT 1 FROM wokker_control_read_views.control_checks c WHERE c.id=p.check_id);
GRANT USAGE ON SCHEMA wokker_control_read_views TO wokker_control_read;
GRANT SELECT ON wokker_control_read_views.restaurants,wokker_control_read_views.control_template_versions,
 wokker_control_read_views.control_checks,wokker_control_read_views.control_check_photos TO wokker_control_read;
RESET ROLE;
SELECT format('GRANT CONNECT ON DATABASE %I TO wokker_control_read',current_database()) \gexec
SELECT format('ALTER ROLE wokker_control_read IN DATABASE %I SET search_path=wokker_control_read_views,pg_catalog',current_database()) \gexec
SELECT format('ALTER ROLE wokker_control_read IN DATABASE %I SET default_transaction_read_only=on',current_database()) \gexec
DO $guard$
BEGIN
 IF EXISTS(SELECT 1 FROM pg_namespace n WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema'
   AND n.nspname NOT IN ('wokker_control_read_views','public') AND has_schema_privilege('wokker_control_read',n.oid,'USAGE,CREATE'))
 OR NOT has_schema_privilege('wokker_control_read','public','USAGE')
 OR has_schema_privilege('wokker_control_read','public','CREATE')
 OR has_database_privilege('wokker_control_read',current_database(),'TEMP,CREATE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname !~ '^pg_' AND n.nspname NOT IN ('information_schema','wokker_control_read_views') AND c.relkind IN ('r','p','v','m','f')
  AND (has_table_privilege('wokker_control_read',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES') OR
    has_any_column_privilege('wokker_control_read',c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
 THEN RAISE EXCEPTION 'HOLD_CONTROL_EFFECTIVE_ACL'; END IF;
END $guard$;
COMMIT;
\echo CONTROL_EXACT_FOUR_CALLABLES_NOLOGIN_HOLD_PEER_AUTH
