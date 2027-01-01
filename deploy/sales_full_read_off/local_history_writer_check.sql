\set ON_ERROR_STOP on
-- Current catalog/session evidence only; no business rows, query text or user names.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1500ms';
WITH expected(rel) AS (VALUES ('sales_records'),('sales_imports'),('sales_iiko_snapshots'),('sales_daily_summary'),('sales_iiko_replaced_records'),('sales_manual_turnover'),('sales_rating_daily_facts'),('sales_daily_plans'),('sales_hall_daily_plans'),('sales_order_type_settings'),('sales_rating_product_settings'),('sales_rating_goal_versions')),
sales AS MATERIALIZED (
 SELECT c.oid,c.relname::text rel,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN expected e ON e.rel=c.relname::text WHERE n.nspname='public'
), potential AS (
 SELECT r.oid,r.rolsuper,r.rolcanlogin FROM pg_roles r WHERE EXISTS(SELECT FROM sales s WHERE has_table_privilege(r.oid,s.oid,'INSERT,UPDATE,DELETE,TRUNCATE') OR has_any_column_privilege(r.oid,s.oid,'INSERT,UPDATE'))
), sessions AS (
 SELECT a.pid,a.usesysid FROM pg_stat_activity a WHERE a.datname=current_database() AND a.backend_type='client backend' AND a.pid<>pg_backend_pid()
)
SELECT json_build_object('kind','SALES_LOCAL_HISTORY_CURRENT_WRITER_CATALOG_NO_ROWS','target_database',current_database(),'target_database_oid',(SELECT oid FROM pg_database WHERE datname=current_database()),
 'target_system_identifier',(SELECT system_identifier::text FROM pg_control_system()),'target_server_version_num',current_setting('server_version_num'),'unix_only',inet_server_addr() IS NULL,
 'expected_tables',12,'found_tables',(SELECT count(*) FROM sales),'plain_tables',(SELECT count(*) FROM sales WHERE relkind='r'),
 'current_other_client_sessions',(SELECT count(*) FROM sessions),
 'current_direct_sales_write_capable_sessions',(SELECT count(*) FROM sessions x JOIN potential p ON p.oid=x.usesysid),
 'non_superuser_login_direct_sales_write_capable_roles',(SELECT count(*) FROM potential WHERE rolcanlogin AND NOT rolsuper),
 'observed_at',statement_timestamp(),'proves_no_past_writes',false);
ROLLBACK;
