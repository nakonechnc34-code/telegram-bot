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
BEGIN;
SET LOCAL statement_timeout='10s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
SELECT :'control_apply'='CONTROL_ROLE_PROVISION_APPROVED'
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_db_oid'
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_sysid'
 AND current_setting('server_version_num')::integer BETWEEN 170000 AND 179999
 AND EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolsuper)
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
  WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND x.grantee=0 AND x.privilege_type IN ('USAGE','CREATE')) AS schema_count,
 (SELECT count(*) FROM pg_database d CROSS JOIN LATERAL aclexplode(COALESCE(d.datacl,acldefault('d',d.datdba))) x
  WHERE d.datname=current_database() AND x.grantee=0 AND x.privilege_type IN ('TEMPORARY','CREATE')) AS database_count,
 (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl,acldefault(CASE WHEN c.relkind='S' THEN 's'::"char" ELSE 'r'::"char" END,c.relowner))) x
  WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
    AND c.relkind IN ('r','p','v','m','f','S') AND x.grantee=0) AS relation_count,
 (SELECT count(*) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace
  CROSS JOIN LATERAL aclexplode(a.attacl) x
  WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND x.grantee=0 AND a.attnum>0 AND NOT a.attisdropped) AS column_count
), verdict AS (
 SELECT matched,schema_count,database_count,relation_count,column_count,
 (SELECT count(*) FROM pg_roles WHERE rolname IN ('wokker_control_read','wokker_control_read_owner')) AS roles,
 (SELECT count(*) FROM pg_namespace WHERE nspname='wokker_control_read_views') AS targets
 FROM shape,public_acl
)
SELECT CASE WHEN matched<>19 THEN 'HOLD_SOURCE_SHAPE'
 WHEN roles<>0 OR targets<>0 THEN 'HOLD_TARGET_ALREADY_EXISTS'
 WHEN schema_count+database_count+relation_count+column_count<>0 THEN 'HOLD_PUBLIC_INHERITANCE'
 ELSE 'CONTROL_PROVISION_SHAPE_OK' END AS status,
 matched=19 AND schema_count+database_count+relation_count+column_count+roles+targets=0 AS shape_ok FROM verdict \gset
\if :shape_ok
\else
ROLLBACK;
\echo :status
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
 IF EXISTS(SELECT 1 FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
   AND n.nspname<>'wokker_control_read_views' AND has_schema_privilege('wokker_control_read',n.oid,'USAGE,CREATE'))
 OR has_database_privilege('wokker_control_read',current_database(),'TEMP,CREATE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname NOT IN ('information_schema','wokker_control_read_views') AND c.relkind IN ('r','p','v','m','f')
  AND (has_table_privilege('wokker_control_read',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES') OR
    has_any_column_privilege('wokker_control_read',c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
 THEN RAISE EXCEPTION 'HOLD_CONTROL_EFFECTIVE_ACL'; END IF;
END $guard$;
COMMIT;
\echo CONTROL_PROVISIONED_NOLOGIN_HOLD_PEER_AUTH
