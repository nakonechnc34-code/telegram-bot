-- Catalog only, no application rows, statistics, policy bodies, DSN, role changes or function calls outside pg_catalog.
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
WITH required(rel,cols) AS (VALUES
 ('restaurants','key name territory_manager_id force_status sort hours'),
 ('users','user_id full_name position restaurant_key login is_fired is_admin'),
 ('control_guest_identity_history','user_id'),
 ('timesheet_workspace_settings','singleton name default_month suggestions revision'),
 ('timesheet_rounding_settings','singleton step_minutes'),
 ('timesheet_records','user_id work_date hours status restaurant_key start_time end_time'),
 ('attendance_import_days','user_id work_date worked_minutes status restaurant_key'),
 ('timesheet_approvals','restaurant_key month_start status'),
 ('positions','id name is_archived sort'),
 ('schedule_role_rules','position_id hourly_rate min_shift_minutes max_shift_minutes minimum_present'),
 ('schedule_restaurant_settings','restaurant_key fot_percent revision'),
 ('schedule_restaurant_hours','restaurant_key weekday open_minute close_minute'),
 ('schedule_days','restaurant_key work_date revision shifts'),
 ('sales_daily_plans','restaurant_key plan_date amount'),
 ('sales_records','restaurant_key sale_date total_amount extra_data')
), required_columns AS (
 SELECT rel,unnest(string_to_array(cols,' ')) col FROM required
), inventory AS (
 SELECT rel,col,c.oid AS rel_oid,c.relkind,format_type(a.atttypid,a.atttypmod) typ,
        c.relrowsecurity AS rls,c.relforcerowsecurity AS forced,
        CASE WHEN c.oid IS NOT NULL THEN has_table_privilege('public',c.oid,'SELECT') OR has_any_column_privilege('public',c.oid,'SELECT') END AS public_read
 FROM required_columns
 LEFT JOIN pg_namespace n ON n.nspname='public'
 LEFT JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=rel
 LEFT JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname=col AND a.attnum>0 AND NOT a.attisdropped
)
SELECT json_build_object('mode','CATALOG_ONLY_HOLD','pg_major',current_setting('server_version_num')::int/10000,
 'database_oid',(SELECT oid FROM pg_database WHERE datname=current_database()),
 'missing',count(*) FILTER(WHERE typ IS NULL OR relkind NOT IN ('r','p')),
 'columns',json_agg(inventory ORDER BY rel,col),
 'existing_namespaces',(SELECT count(*) FROM pg_namespace WHERE nspname IN ('wk_times','wk_shifts')),
 'existing_roles',(SELECT count(*) FROM pg_roles WHERE rolname IN ('wk_times_reader','wk_shifts_reader','wk_times_owner','wk_shifts_owner')))
FROM inventory;
ROLLBACK;
