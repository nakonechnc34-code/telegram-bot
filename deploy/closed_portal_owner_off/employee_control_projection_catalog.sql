-- Catalog only, no business data or grants. Exact #1111 and existing migrations 000/008/009/014/016/027/028.
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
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
 matched,schema_count,database_count,relation_count,column_count,roles,targets FROM verdict;
ROLLBACK;
