-- Read-only catalogue check for a SECONDARY standalone projection DB only.
-- Execute as named reader, NEVER as postgres, never against restored source.
-- Returns one boolean and no user/business rows. No role grants or DDL.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '2s';
SET LOCAL lock_timeout = '1s';
WITH identity AS (
  SELECT oid, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls,
         rolcanlogin, rolinherit
  FROM pg_catalog.pg_roles WHERE rolname = current_user
), app_rel AS (
  SELECT c.oid, c.relname, c.relkind, c.relowner, c.reloptions, n.nspname
  FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
  WHERE left(n.nspname,3)<>'pg_' AND n.nspname <> 'information_schema'
), cols AS (
  SELECT r.*, a.attname, a.attnum
  FROM app_rel r JOIN pg_catalog.pg_attribute a ON r.oid=a.attrelid
  WHERE a.attnum > 0 AND NOT a.attisdropped AND r.relkind IN ('r','p','v','m','f')
)
SELECT
 current_database()='sales_history_projection' AND current_user='sales_history_reader'
 AND session_user=current_user
 AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
 AND current_setting('listen_addresses')=''
 AND current_setting('server_version_num')::int/10000=17
 AND current_setting('default_transaction_read_only')='on'
 AND EXISTS(SELECT FROM identity WHERE rolcanlogin AND NOT
  (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_auth_members WHERE member=(SELECT oid FROM identity))
 AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_namespace n WHERE left(n.nspname,3)<>'pg_'
  AND n.nspname<>'information_schema' AND
  (n.nspowner=(SELECT oid FROM identity) OR has_schema_privilege(n.oid,'CREATE')))
 AND NOT EXISTS(SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
  WHERE left(n.nspname,3)<>'pg_' AND n.nspname<>'information_schema' AND
  (p.proowner=(SELECT oid FROM identity) OR has_function_privilege(p.oid,'EXECUTE')))
 AND NOT EXISTS(SELECT FROM app_rel r WHERE r.relowner=(SELECT oid FROM identity)
  OR (CASE WHEN r.relkind='S' THEN has_sequence_privilege(r.oid,'USAGE,SELECT,UPDATE')
       WHEN r.relkind IN ('r','p','v','m','f') THEN
        has_table_privilege(r.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
        OR (has_table_privilege(r.oid,'SELECT') AND (r.nspname,r.relname)<>('pilot','daily'))
       ELSE false END))
 AND NOT EXISTS(SELECT FROM cols r WHERE has_column_privilege(r.oid,r.attnum,'INSERT,UPDATE,REFERENCES')
    OR (has_column_privilege(r.oid,r.attnum,'SELECT') AND (r.nspname,r.relname)<>('pilot','daily')))
 AND EXISTS(SELECT FROM app_rel r WHERE (r.nspname,r.relname)=('pilot','daily')
    AND r.relkind='v' AND 'security_barrier=true'=ANY(r.reloptions)
    AND has_table_privilege(r.oid,'SELECT')
    AND EXISTS(SELECT FROM pg_catalog.pg_roles p WHERE p.oid=r.relowner AND NOT p.rolcanlogin AND NOT p.rolsuper))
 AND (SELECT array_agg(attname::text ORDER BY attname) FROM cols
    WHERE (nspname,relname)=('pilot','daily'))=ARRAY['complete','day','restaurant_key','revision','turnover']::text[]
 AS catalog_ok;
ROLLBACK;
