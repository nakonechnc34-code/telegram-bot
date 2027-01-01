\set ON_ERROR_STOP on
-- OFF only. Explicit separately approved NOLOGIN authority. No HBA/ident/socket
-- or LOGIN transition, no business record SELECT or write, no global revokes.
-- Set exact expected_database_oid, expected_system_identifier, expected_columns
-- from protected catalog receipt; source-column metadata must be identical.
BEGIN;
SET LOCAL statement_timeout='10s';
SET LOCAL lock_timeout='1500ms';
WITH expected(rel,col) AS (VALUES ('restaurants','key'),('restaurants','name'),('restaurants','address'),('restaurants','sort'),('restaurants','force_status'),('restaurants','territory_manager_id'),('users','user_id'),('users','full_name'),('users','position'),('control_guest_identity_history','user_id'),('control_guest_identity_history','full_name'),('control_guest_identity_history','login'),('restaurant_integrations','restaurant_key'),('restaurant_integrations','iiko_name'),('restaurant_integrations','iiko_code'),('sales_imports','id'),('sales_imports','restaurant_key'),('sales_imports','upload_date'),('sales_imports','processed_at'),('sales_imports','rows_count'),('sales_imports','status'),('sales_imports','filename'),('sales_imports','error_message'),('sales_imports','uploaded_by'),('sales_records','id'),('sales_records','restaurant_key'),('sales_records','sale_date'),('sales_records','category'),('sales_records','subcategory'),('sales_records','product_name'),('sales_records','sku'),('sales_records','quantity'),('sales_records','unit_price'),('sales_records','total_amount'),('sales_records','cost_amount'),('sales_records','profit_amount'),('sales_records','profit_margin'),('sales_records','payment_method'),('sales_records','shift_number'),('sales_records','discount_amount'),('sales_records','employee_name'),('sales_records','extra_data'),('sales_records','import_id'),('sales_iiko_snapshots','restaurant_key'),('sales_iiko_snapshots','sale_date'),('sales_iiko_snapshots','import_id'),('sales_iiko_snapshots','observed_at'),('sales_daily_summary','restaurant_key'),('sales_daily_summary','summary_date'),('sales_daily_summary','total_sales'),('sales_daily_summary','total_cost'),('sales_daily_summary','total_profit'),('sales_daily_summary','avg_margin'),('sales_daily_summary','total_items_sold'),('sales_daily_summary','total_transactions'),('sales_daily_summary','avg_check'),('sales_daily_summary','cash_sales'),('sales_daily_summary','card_sales'),('sales_daily_summary','online_sales'),('sales_daily_summary','unique_products'),('sales_order_type_settings','id'),('sales_order_type_settings','mapping'),('sales_order_type_settings','hall_methods'),('sales_daily_plans','restaurant_key'),('sales_daily_plans','plan_date'),('sales_daily_plans','amount'),('sales_hall_daily_plans','restaurant_key'),('sales_hall_daily_plans','plan_date'),('sales_hall_daily_plans','amount'),('sales_rating_daily_facts','restaurant_key'),('sales_rating_daily_facts','sale_date'),('sales_rating_daily_facts','fingerprint'),('sales_rating_daily_facts','quantities'),('sales_rating_daily_facts','checked_at'),('sales_rating_daily_facts','last_attempt_at'),('sales_rating_product_settings','category'),('sales_rating_product_settings','product_ids'),('sales_rating_goal_versions','effective_from'),('sales_rating_goal_versions','starters'),('sales_rating_goal_versions','extras'),('sales_rating_goal_versions','topping'),('sales_rating_goal_versions','lemonades')), actual AS (
 SELECT c.relname::text rel,a.attname::text col,format_type(a.atttypid,a.atttypmod) typ,c.relrowsecurity,c.relforcerowsecurity,c.relkind::text
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid WHERE n.nspname='public' AND a.attnum>0 AND NOT a.attisdropped
), proof AS (
 SELECT count(*) expected,count(a.col) found,jsonb_agg(jsonb_build_array(e.rel,e.col,a.typ,a.relkind,a.relrowsecurity,a.relforcerowsecurity) ORDER BY e.rel,e.col) columns
 FROM expected e LEFT JOIN actual a USING(rel,col)
)
SELECT current_user='postgres' AND session_user='postgres' AND current_database()='postgres'
 AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL
 AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_database_oid'
 AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system_identifier'
 AND proof.expected=82 AND proof.found=82 AND proof.columns=:'expected_columns'::jsonb
 AND NOT EXISTS(SELECT FROM pg_roles WHERE rolname IN ('wokker_sales_full_view_owner','wokker_sales_full_reader'))
 AND NOT EXISTS(SELECT FROM pg_namespace WHERE nspname='sales_full_read') AS sales_full_precheck_ok
 FROM proof \gset
\if :sales_full_precheck_ok
\else
ROLLBACK;
\echo HOLD_SALES_FULL_READ_NOLOGIN_PRECHECK
SELECT 1/0;
\endif
CREATE ROLE wokker_sales_full_view_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE wokker_sales_full_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
ALTER ROLE wokker_sales_full_reader SET default_transaction_read_only=on;
CREATE SCHEMA sales_full_read AUTHORIZATION wokker_sales_full_view_owner;
REVOKE ALL ON SCHEMA sales_full_read FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO wokker_sales_full_view_owner;
GRANT SELECT(key,name,address,sort,force_status,territory_manager_id) ON public.restaurants TO wokker_sales_full_view_owner;
GRANT SELECT(user_id,full_name,position) ON public.users TO wokker_sales_full_view_owner;
GRANT SELECT(user_id,full_name,login) ON public.control_guest_identity_history TO wokker_sales_full_view_owner;
GRANT SELECT(restaurant_key,iiko_name,iiko_code) ON public.restaurant_integrations TO wokker_sales_full_view_owner;
GRANT SELECT(id,restaurant_key,upload_date,processed_at,rows_count,status,filename,error_message,uploaded_by) ON public.sales_imports TO wokker_sales_full_view_owner;
GRANT SELECT(id,restaurant_key,sale_date,category,subcategory,product_name,sku,quantity,unit_price,total_amount,cost_amount,profit_amount,profit_margin,payment_method,shift_number,discount_amount,employee_name,extra_data,import_id) ON public.sales_records TO wokker_sales_full_view_owner;
GRANT SELECT(restaurant_key,sale_date,import_id,observed_at) ON public.sales_iiko_snapshots TO wokker_sales_full_view_owner;
GRANT SELECT(restaurant_key,summary_date,total_sales,total_cost,total_profit,avg_margin,total_items_sold,total_transactions,avg_check,cash_sales,card_sales,online_sales,unique_products) ON public.sales_daily_summary TO wokker_sales_full_view_owner;
GRANT SELECT(id,mapping,hall_methods) ON public.sales_order_type_settings TO wokker_sales_full_view_owner;
GRANT SELECT(restaurant_key,plan_date,amount) ON public.sales_daily_plans,public.sales_hall_daily_plans TO wokker_sales_full_view_owner;
GRANT SELECT(restaurant_key,sale_date,fingerprint,quantities,checked_at,last_attempt_at) ON public.sales_rating_daily_facts TO wokker_sales_full_view_owner;
GRANT SELECT(category,product_ids) ON public.sales_rating_product_settings TO wokker_sales_full_view_owner;
GRANT SELECT(effective_from,starters,extras,topping,lemonades) ON public.sales_rating_goal_versions TO wokker_sales_full_view_owner;
SET ROLE wokker_sales_full_view_owner;
-- Every point-bearing relation independently applies the explicit server scope.
CREATE VIEW sales_full_read.restaurants WITH (security_barrier=true) AS
 SELECT key,name,address,sort,force_status,territory_manager_id FROM public.restaurants
 WHERE key IN (SELECT jsonb_array_elements_text(COALESCE(current_setting('wokker_sales_read.keys',true),'[]')::jsonb))
 AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис';
CREATE VIEW sales_full_read.sales_records WITH (security_barrier=true) AS
 SELECT sr.id,sr.restaurant_key,sr.sale_date,sr.category,sr.subcategory,sr.product_name,sr.sku,sr.quantity,sr.unit_price,sr.total_amount,sr.cost_amount,sr.profit_amount,sr.profit_margin,sr.payment_method,sr.shift_number,sr.discount_amount,
 CASE WHEN EXISTS(SELECT 1 FROM public.control_guest_identity_history g WHERE lower(btrim(sr.employee_name)) IN (NULLIF(lower(btrim(g.full_name)),''),NULLIF(lower(btrim(g.login)),''))) THEN NULL ELSE sr.employee_name END AS employee_name,
 COALESCE((SELECT jsonb_object_agg(k,v) FROM jsonb_each(CASE WHEN jsonb_typeof(sr.extra_data::jsonb)='object' THEN sr.extra_data::jsonb ELSE '{}'::jsonb END) t(k,v) WHERE k IN ('check_count','guest_count','iiko_confirmed_empty','iiko_hour_checks_contribution','iiko_hour_discount_contribution','opening_hour','reported_discount','source_restaurant')),'{}'::jsonb) AS extra_data,
 sr.import_id FROM public.sales_records sr
 WHERE sr.restaurant_key IN (SELECT key FROM sales_full_read.restaurants) AND sr.sale_date<=NULLIF(current_setting('wokker_sales_read.cutoff',true),'')::date;
CREATE VIEW sales_full_read.sales_imports WITH (security_barrier=true) AS
 SELECT si.id,si.restaurant_key,si.upload_date,si.processed_at,si.rows_count,si.status,
 CASE WHEN EXISTS(SELECT 1 FROM public.control_guest_identity_history h WHERE h.user_id=si.uploaded_by) THEN 'Отчёт' ELSE si.filename END filename,
 CASE WHEN EXISTS(SELECT 1 FROM public.control_guest_identity_history h WHERE h.user_id=si.uploaded_by) THEN NULL ELSE si.error_message END error_message,si.uploaded_by
 FROM public.sales_imports si WHERE si.restaurant_key IN (SELECT key FROM sales_full_read.restaurants)
 AND (si.upload_date::date<=NULLIF(current_setting('wokker_sales_read.cutoff',true),'')::date OR EXISTS(SELECT 1 FROM sales_full_read.sales_records sr WHERE sr.import_id=si.id));
CREATE VIEW sales_full_read.users WITH (security_barrier=true) AS
 SELECT u.user_id,CASE WHEN lower(btrim(COALESCE(u.position,'')))='тайный гость' OR EXISTS(SELECT 1 FROM public.control_guest_identity_history h WHERE h.user_id=u.user_id) THEN NULL ELSE u.full_name END full_name,
 CASE WHEN EXISTS(SELECT 1 FROM public.control_guest_identity_history h WHERE h.user_id=u.user_id) THEN 'тайный гость' ELSE u.position END position
 FROM public.users u WHERE u.user_id IN (SELECT territory_manager_id FROM sales_full_read.restaurants UNION SELECT uploaded_by FROM sales_full_read.sales_imports);
CREATE VIEW sales_full_read.control_guest_identity_history WITH (security_barrier=true) AS
 SELECT DISTINCT h.user_id FROM public.control_guest_identity_history h WHERE h.user_id IN (SELECT uploaded_by FROM sales_full_read.sales_imports);
CREATE VIEW sales_full_read.restaurant_integrations WITH (security_barrier=true) AS
 SELECT restaurant_key,iiko_name,iiko_code FROM public.restaurant_integrations WHERE restaurant_key IN (SELECT key FROM sales_full_read.restaurants);
CREATE VIEW sales_full_read.sales_iiko_snapshots WITH (security_barrier=true) AS
 SELECT restaurant_key,sale_date,import_id,observed_at FROM public.sales_iiko_snapshots WHERE restaurant_key IN (SELECT key FROM sales_full_read.restaurants) AND sale_date<=NULLIF(current_setting('wokker_sales_read.cutoff',true),'')::date;
CREATE VIEW sales_full_read.sales_daily_summary WITH (security_barrier=true) AS
 SELECT restaurant_key,summary_date,total_sales,total_cost,total_profit,avg_margin,total_items_sold,total_transactions,avg_check,cash_sales,card_sales,online_sales,unique_products FROM public.sales_daily_summary WHERE restaurant_key IN (SELECT key FROM sales_full_read.restaurants) AND summary_date<=NULLIF(current_setting('wokker_sales_read.cutoff',true),'')::date;
CREATE VIEW sales_full_read.sales_daily_plans WITH (security_barrier=true) AS
 SELECT restaurant_key,plan_date,amount FROM public.sales_daily_plans WHERE restaurant_key IN (SELECT key FROM sales_full_read.restaurants);
CREATE VIEW sales_full_read.sales_hall_daily_plans WITH (security_barrier=true) AS
 SELECT restaurant_key,plan_date,amount FROM public.sales_hall_daily_plans WHERE restaurant_key IN (SELECT key FROM sales_full_read.restaurants);
CREATE VIEW sales_full_read.sales_rating_daily_facts WITH (security_barrier=true) AS
 SELECT restaurant_key,sale_date,fingerprint,quantities,checked_at,last_attempt_at FROM public.sales_rating_daily_facts WHERE restaurant_key IN (SELECT key FROM sales_full_read.restaurants) AND sale_date<=NULLIF(current_setting('wokker_sales_read.cutoff',true),'')::date;
CREATE VIEW sales_full_read.sales_order_type_settings WITH (security_barrier=true) AS SELECT id,mapping,hall_methods FROM public.sales_order_type_settings;
CREATE VIEW sales_full_read.sales_rating_product_settings WITH (security_barrier=true) AS SELECT category,product_ids FROM public.sales_rating_product_settings;
CREATE VIEW sales_full_read.sales_rating_goal_versions WITH (security_barrier=true) AS SELECT effective_from,starters,extras,topping,lemonades FROM public.sales_rating_goal_versions;
RESET ROLE;
GRANT USAGE ON SCHEMA sales_full_read TO wokker_sales_full_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA sales_full_read TO wokker_sales_full_reader;

-- Exact role and read-visible relation identities; no effective raw table,
-- column, sequence, definer, create or write authority.
DO $guard$
DECLARE role_name text:='wokker_sales_full_reader'; rel record; seen text[]:='{}';
BEGIN
 IF EXISTS(SELECT FROM pg_roles WHERE rolname IN ('wokker_sales_full_view_owner','wokker_sales_full_reader')
   AND (rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR rolinherit))
  OR (SELECT rolconnlimit FROM pg_roles WHERE rolname=role_name)<>0
  OR EXISTS(SELECT FROM pg_auth_members WHERE member IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_sales_full_view_owner','wokker_sales_full_reader'))
        OR roleid IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_sales_full_view_owner','wokker_sales_full_reader')))
  OR has_database_privilege(role_name,current_database(),'CREATE,TEMP')
  OR EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND has_schema_privilege(role_name,n.oid,'CREATE'))
  OR EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef AND has_schema_privilege(role_name,n.oid,'USAGE') AND has_function_privilege(role_name,f.oid,'EXECUTE'))
  OR EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(role_name,c.oid,'USAGE,SELECT,UPDATE') ELSE false END)
 THEN RAISE EXCEPTION 'HOLD_SALES_FULL_ROLE_EFFECTIVE_CAPABILITIES'; END IF;
 FOR rel IN SELECT n.nspname,c.relname,c.relkind,c.relowner,c.reloptions,
  has_table_privilege(role_name,c.oid,'SELECT') tab,has_any_column_privilege(role_name,c.oid,'SELECT') col,
  has_table_privilege(role_name,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(role_name,c.oid,'INSERT,UPDATE,REFERENCES') writes
  FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND c.relkind IN ('r','p','v','m','f')
 LOOP
  IF rel.writes THEN RAISE EXCEPTION 'HOLD_SALES_FULL_WRITE_PRIVILEGE'; END IF;
  IF rel.tab OR rel.col THEN
   IF rel.nspname<>'sales_full_read' OR rel.relkind<>'v' OR NOT rel.tab OR rel.relowner<>(SELECT oid FROM pg_roles WHERE rolname='wokker_sales_full_view_owner') OR ('security_barrier=true'=ANY(rel.reloptions)) IS NOT TRUE THEN
     RAISE EXCEPTION 'HOLD_SALES_FULL_UNEXPECTED_READ_PRIVILEGE';
   END IF;
   seen:=array_append(seen,rel.relname::text);
  END IF;
 END LOOP;
 IF (SELECT array_agg(x ORDER BY x) FROM unnest(seen) x) IS DISTINCT FROM ARRAY['control_guest_identity_history','restaurant_integrations','restaurants','sales_daily_plans','sales_daily_summary','sales_hall_daily_plans','sales_iiko_snapshots','sales_imports','sales_order_type_settings','sales_rating_daily_facts','sales_rating_goal_versions','sales_rating_product_settings','sales_records','users']::text[]
 THEN RAISE EXCEPTION 'HOLD_SALES_FULL_VIEWS'; END IF;
END
$guard$;
SELECT 'SALES_FULL_READ_NOLOGIN_CANDIDATE_COMMIT_PENDING' AS classification,
 encode(sha256(convert_to(jsonb_agg(jsonb_build_array(c.relname,pg_get_viewdef(c.oid,false),c.reloptions) ORDER BY c.relname)::text,'UTF8')),'hex') AS view_digest,
 count(*) AS views
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sales_full_read' AND c.relkind='v';
COMMIT;
\echo SALES_FULL_READ_NOLOGIN_VIEWS_ONLY_APPLIED
