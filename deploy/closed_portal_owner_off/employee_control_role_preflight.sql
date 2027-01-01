-- READ ONLY catalog preflight. Run only on exact approved target.
-- No data rows, credentials, DDL, role changes or public revocations.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '4s';
SET LOCAL lock_timeout = '1s';
WITH reader AS (
 SELECT * FROM pg_roles WHERE rolname='wokker_control_read'
), owner AS (
 SELECT * FROM pg_roles WHERE rolname='wokker_control_read_owner'
), target AS (
 SELECT * FROM pg_namespace WHERE nspname='wokker_control_read_views'
), expected(table_name,columns) AS (VALUES
 ('restaurants',ARRAY['force_status','key','name','territory_manager_id']::text[]),
 ('control_checks',ARRAY['answers','completed_at','due_at','guest_id','id','report_state','restaurant_key','rework_by','score','self_started_by','version_id']::text[]),
 ('control_template_versions',ARRAY['definition','id']::text[]),
 ('control_check_photos',ARRAY['check_id','question_key']::text[])
), projection AS (
 SELECT c.oid,c.relname,c.relowner,c.relkind,c.reloptions,
 ARRAY(SELECT a.attname::text FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attname) AS columns
 FROM pg_class c JOIN target n ON n.oid=c.relnamespace
 WHERE c.relkind IN ('r','p','v','m','f')
), checks AS (
 SELECT
 (SELECT count(*) FROM reader)=1 AS reader_exists,
 (SELECT count(*) FROM owner)=1 AS owner_exists,
 (SELECT count(*) FROM target)=1 AS schema_exists,
 EXISTS(SELECT 1 FROM reader r WHERE r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls OR r.rolinherit)
  AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid)) AS reader_role_ok,
 EXISTS(SELECT 1 FROM owner r WHERE NOT (r.rolcanlogin OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls OR r.rolinherit)
  AND NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid)) AS owner_role_ok,
 EXISTS(SELECT 1 FROM reader r WHERE NOT has_schema_privilege(r.oid,'public','USAGE')) AS public_usage_denied,
 EXISTS(SELECT 1 FROM reader r WHERE NOT has_database_privilege(r.oid,current_database(),'TEMP,CREATE')) AS database_create_denied,
 EXISTS(SELECT 1 FROM reader r JOIN target n ON true WHERE has_schema_privilege(r.oid,n.oid,'USAGE') AND NOT has_schema_privilege(r.oid,n.oid,'CREATE')
  AND NOT EXISTS(SELECT 1 FROM pg_namespace x WHERE x.nspname NOT LIKE 'pg_%' AND x.nspname<>'information_schema' AND x.oid<>n.oid AND has_schema_privilege(r.oid,x.oid,'USAGE'))) AS schema_scope_ok,
 (SELECT count(*) FROM projection)=4 AND (SELECT count(*) FROM projection p JOIN expected e ON p.relname=e.table_name
  JOIN owner o ON p.relowner=o.oid WHERE p.relkind='v' AND 'security_barrier=true'=ANY(p.reloptions) AND p.columns=e.columns)=4 AS exact_projection_shape,
 EXISTS(SELECT 1 FROM reader r WHERE
  (SELECT count(*) FROM projection p WHERE has_table_privilege(r.oid,p.oid,'SELECT') AND NOT has_table_privilege(r.oid,p.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES'))=4
  AND NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
   AND c.relkind IN ('r','p','v','m','f') AND c.oid NOT IN(SELECT oid FROM projection)
   AND (has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
    OR has_any_column_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))) AS no_other_data_acl
)
SELECT CASE WHEN NOT reader_exists OR NOT owner_exists OR NOT schema_exists THEN 'HOLD_CONTROL_ROLE_OR_SCHEMA_ABSENT'
 WHEN NOT public_usage_denied THEN 'HOLD_CONTROL_PUBLIC_SCOPE'
 WHEN reader_role_ok AND owner_role_ok AND database_create_denied AND schema_scope_ok AND exact_projection_shape AND no_other_data_acl
 THEN 'CONTROL_CATALOG_SHAPE_ONLY_HOLD_LIVE_ROLE_AND_VIEW_PREDICATES'
 ELSE 'HOLD_CONTROL_ACL_OR_PROJECTION' END AS status,
 reader_exists,owner_exists,schema_exists,reader_role_ok,owner_role_ok,public_usage_denied,database_create_denied,
 schema_scope_ok,exact_projection_shape,no_other_data_acl FROM checks;
ROLLBACK;
