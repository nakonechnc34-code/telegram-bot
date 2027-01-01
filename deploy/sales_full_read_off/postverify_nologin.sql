\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1500ms';
WITH expected(rel,col) AS (VALUES ('restaurants','key'),('restaurants','name'),('restaurants','address'),('restaurants','sort'),('restaurants','force_status'),('restaurants','territory_manager_id'),('users','user_id'),('users','full_name'),('users','position'),('control_guest_identity_history','user_id'),('control_guest_identity_history','full_name'),('control_guest_identity_history','login'),('restaurant_integrations','restaurant_key'),('restaurant_integrations','iiko_name'),('restaurant_integrations','iiko_code'),('sales_imports','id'),('sales_imports','restaurant_key'),('sales_imports','upload_date'),('sales_imports','processed_at'),('sales_imports','rows_count'),('sales_imports','status'),('sales_imports','filename'),('sales_imports','error_message'),('sales_imports','uploaded_by'),('sales_records','id'),('sales_records','restaurant_key'),('sales_records','sale_date'),('sales_records','category'),('sales_records','subcategory'),('sales_records','product_name'),('sales_records','sku'),('sales_records','quantity'),('sales_records','unit_price'),('sales_records','total_amount'),('sales_records','cost_amount'),('sales_records','profit_amount'),('sales_records','profit_margin'),('sales_records','payment_method'),('sales_records','shift_number'),('sales_records','discount_amount'),('sales_records','employee_name'),('sales_records','extra_data'),('sales_records','import_id'),('sales_iiko_snapshots','restaurant_key'),('sales_iiko_snapshots','sale_date'),('sales_iiko_snapshots','import_id'),('sales_iiko_snapshots','observed_at'),('sales_daily_summary','restaurant_key'),('sales_daily_summary','summary_date'),('sales_daily_summary','total_sales'),('sales_daily_summary','total_cost'),('sales_daily_summary','total_profit'),('sales_daily_summary','avg_margin'),('sales_daily_summary','total_items_sold'),('sales_daily_summary','total_transactions'),('sales_daily_summary','avg_check'),('sales_daily_summary','cash_sales'),('sales_daily_summary','card_sales'),('sales_daily_summary','online_sales'),('sales_daily_summary','unique_products'),('sales_order_type_settings','id'),('sales_order_type_settings','mapping'),('sales_order_type_settings','hall_methods'),('sales_daily_plans','restaurant_key'),('sales_daily_plans','plan_date'),('sales_daily_plans','amount'),('sales_hall_daily_plans','restaurant_key'),('sales_hall_daily_plans','plan_date'),('sales_hall_daily_plans','amount'),('sales_rating_daily_facts','restaurant_key'),('sales_rating_daily_facts','sale_date'),('sales_rating_daily_facts','fingerprint'),('sales_rating_daily_facts','quantities'),('sales_rating_daily_facts','checked_at'),('sales_rating_daily_facts','last_attempt_at'),('sales_rating_product_settings','category'),('sales_rating_product_settings','product_ids'),('sales_rating_goal_versions','effective_from'),('sales_rating_goal_versions','starters'),('sales_rating_goal_versions','extras'),('sales_rating_goal_versions','topping'),('sales_rating_goal_versions','lemonades')), roles AS (
 SELECT * FROM pg_roles WHERE rolname IN ('wokker_sales_full_view_owner','wokker_sales_full_reader')
), relations AS (
 SELECT n.nspname::text ns,c.relname::text rel,c.oid,c.relkind,c.relowner,c.reloptions,c.relacl,
 has_table_privilege('wokker_sales_full_reader',c.oid,'SELECT') reader_tab,
 has_any_column_privilege('wokker_sales_full_reader',c.oid,'SELECT') reader_col,
 has_table_privilege('wokker_sales_full_reader',c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege('wokker_sales_full_reader',c.oid,'INSERT,UPDATE,REFERENCES') reader_write,
 has_table_privilege('wokker_sales_full_view_owner',c.oid,'SELECT') owner_tab,
 has_table_privilege('wokker_sales_full_view_owner',c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege('wokker_sales_full_view_owner',c.oid,'INSERT,UPDATE,REFERENCES') owner_write
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND c.relkind IN ('r','p','v','m','f')
), owner_columns AS (
 SELECT r.ns,r.rel,a.attname::text col FROM relations r JOIN pg_attribute a ON a.attrelid=r.oid
 WHERE r.ns<>'sales_full_read' AND a.attnum>0 AND NOT a.attisdropped AND has_column_privilege('wokker_sales_full_view_owner',r.oid,a.attnum,'SELECT')
), views AS (
 SELECT r.*,pg_get_viewdef(r.oid,false) definition FROM relations r WHERE r.ns='sales_full_read'
), digest AS (
 SELECT encode(sha256(convert_to(jsonb_agg(jsonb_build_array(rel,definition,reloptions) ORDER BY rel)::text,'UTF8')),'hex') h FROM views
), result AS (
 SELECT
 current_user='postgres' AND session_user='postgres' AND current_database()='postgres' AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_database_oid'
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system_identifier' AS identity_ok,
 (SELECT count(*)=2 AND bool_and(NOT (rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR rolinherit)) FROM roles)
 AND (SELECT rolconnlimit=0 FROM roles WHERE rolname='wokker_sales_full_reader')
 AND NOT EXISTS(SELECT FROM pg_auth_members WHERE member IN (SELECT oid FROM roles) OR roleid IN (SELECT oid FROM roles))
 AND (SELECT count(*)=1 AND bool_and(setdatabase=0 AND setconfig=ARRAY['default_transaction_read_only=on']) FROM pg_db_role_setting WHERE setrole=(SELECT oid FROM roles WHERE rolname='wokker_sales_full_reader')) AS roles_off,
 (SELECT count(*)=14 AND bool_and(relkind='v' AND relowner=(SELECT oid FROM roles WHERE rolname='wokker_sales_full_view_owner') AND ('security_barrier=true'=ANY(reloptions)) IS TRUE AND reader_tab AND NOT reader_write) FROM views)
 AND (SELECT array_agg(rel ORDER BY rel)=ARRAY['control_guest_identity_history','restaurant_integrations','restaurants','sales_daily_plans','sales_daily_summary','sales_hall_daily_plans','sales_iiko_snapshots','sales_imports','sales_order_type_settings','sales_rating_daily_facts','sales_rating_goal_versions','sales_rating_product_settings','sales_records','users']::text[] FROM views)
 AND digest.h=:'expected_view_digest'
 AND NOT EXISTS(SELECT FROM views v CROSS JOIN LATERAL aclexplode(COALESCE(v.relacl,acldefault('r',v.relowner))) a WHERE a.grantee NOT IN (SELECT oid FROM roles) OR a.grantee=(SELECT oid FROM roles WHERE rolname='wokker_sales_full_reader') AND (a.privilege_type<>'SELECT' OR a.is_grantable))
 AND NOT EXISTS(SELECT FROM pg_namespace n CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='sales_full_read' AND (a.grantee NOT IN (SELECT oid FROM roles) OR a.grantee=(SELECT oid FROM roles WHERE rolname='wokker_sales_full_reader') AND (a.privilege_type<>'USAGE' OR a.is_grantable))) AS views_ok,
 NOT EXISTS(SELECT FROM relations WHERE ns<>'sales_full_read' AND (reader_tab OR reader_col OR reader_write OR owner_tab OR owner_write))
 AND NOT EXISTS(SELECT ns,rel,col FROM owner_columns EXCEPT SELECT 'public',rel,col FROM expected)
 AND NOT EXISTS(SELECT 'public',rel,col FROM expected EXCEPT SELECT ns,rel,col FROM owner_columns)
 AND (SELECT count(*)=82 FROM owner_columns) AS data_acl_ok,
 NOT has_database_privilege('wokker_sales_full_reader',current_database(),'CREATE,TEMP')
 AND NOT has_database_privilege('wokker_sales_full_view_owner',current_database(),'CREATE,TEMP')
 AND NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND (has_schema_privilege('wokker_sales_full_reader',n.oid,'CREATE') OR n.nspname<>'sales_full_read' AND has_schema_privilege('wokker_sales_full_view_owner',n.oid,'CREATE')))
 AND NOT EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef AND ((has_schema_privilege('wokker_sales_full_reader',n.oid,'USAGE') AND has_function_privilege('wokker_sales_full_reader',f.oid,'EXECUTE')) OR (has_schema_privilege('wokker_sales_full_view_owner',n.oid,'USAGE') AND has_function_privilege('wokker_sales_full_view_owner',f.oid,'EXECUTE'))))
 AND NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind='S' THEN has_sequence_privilege('wokker_sales_full_reader',c.oid,'USAGE,SELECT,UPDATE') OR has_sequence_privilege('wokker_sales_full_view_owner',c.oid,'USAGE,SELECT,UPDATE') ELSE false END) AS capabilities_ok,
 NOT EXISTS(SELECT FROM pg_hba_file_rules WHERE error IS NOT NULL OR user_name && ARRAY['wokker_sales_full_reader','wokker_sales_full_view_owner','+wokker_sales_full_reader','+wokker_sales_full_view_owner'])
 AND NOT EXISTS(SELECT FROM pg_ident_file_mappings WHERE error IS NOT NULL OR pg_username IN ('wokker_sales_full_reader','wokker_sales_full_view_owner')) AS hba_ident_off,
 digest.h AS view_digest FROM digest
)
SELECT COALESCE(identity_ok AND roles_off AND views_ok AND data_acl_ok AND capabilities_ok AND hba_ident_off,false) AS proof_ok,
 json_build_object('kind','SALES_FULL_READ_NOLOGIN_POSTVERIFY_NO_ROWS','identity_ok',identity_ok,'roles_off',roles_off,'views_ok',views_ok,'data_acl_ok',data_acl_ok,'capabilities_ok',capabilities_ok,'hba_ident_off',hba_ident_off,'view_digest',view_digest,'source_columns',82,'views',14)::text AS proof_json FROM result \gset
\echo :proof_json
ROLLBACK;
\if :proof_ok
\echo SALES_FULL_READ_NOLOGIN_POSTVERIFY_OK
\else
SELECT 1/0;
\endif
