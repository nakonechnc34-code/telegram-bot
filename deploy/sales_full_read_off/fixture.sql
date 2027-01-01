-- DISPOSABLE CI ONLY. Never apply to the real restored database.
REVOKE TEMP ON DATABASE postgres FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,address text,sort int,force_status text,territory_manager_id bigint);
CREATE TABLE public.users(user_id bigint PRIMARY KEY,full_name text,position text,login text,password_hash text);
CREATE TABLE public.control_guest_identity_history(user_id bigint,full_name text,login text);
CREATE TABLE public.restaurant_integrations(restaurant_key text,iiko_name text,iiko_code text,api_key text,client_secret text);
CREATE TABLE public.sales_imports(id bigint PRIMARY KEY,restaurant_key text,upload_date timestamptz,processed_at timestamptz,rows_count bigint,status text,filename text,error_message text,uploaded_by bigint,file_path text);
CREATE TABLE public.sales_records(id bigint PRIMARY KEY,restaurant_key text,sale_date date,category text,subcategory text,product_name text,sku text,quantity numeric,unit_price numeric,total_amount numeric,cost_amount numeric,profit_amount numeric,profit_margin numeric,payment_method text,shift_number text,discount_amount numeric,employee_name text,extra_data jsonb,import_id bigint);
CREATE TABLE public.sales_iiko_snapshots(restaurant_key text,sale_date date,import_id bigint,observed_at timestamptz);
CREATE TABLE public.sales_daily_summary(restaurant_key text,summary_date date,total_sales numeric,total_cost numeric,total_profit numeric,avg_margin numeric,total_items_sold bigint,total_transactions bigint,avg_check numeric,cash_sales numeric,card_sales numeric,online_sales numeric,unique_products bigint);
CREATE TABLE public.sales_order_type_settings(id int PRIMARY KEY,mapping jsonb,hall_methods jsonb);
CREATE TABLE public.sales_daily_plans(restaurant_key text,plan_date date,amount numeric,updated_by bigint,updated_at timestamptz);
CREATE TABLE public.sales_hall_daily_plans(LIKE public.sales_daily_plans);
CREATE TABLE public.sales_rating_daily_facts(restaurant_key text,sale_date date,fingerprint text,quantities jsonb,checked_at timestamptz,last_attempt_at timestamptz);
CREATE TABLE public.sales_rating_product_settings(category text,product_ids uuid[]);
CREATE TABLE public.sales_rating_goal_versions(effective_from date,starters int,extras int,topping int,lemonades int);
CREATE TABLE public.sales_iiko_replaced_records(id int);
CREATE TABLE public.sales_manual_turnover(id int);
CREATE ROLE wokker_sales_full_view_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE wokker_sales_full_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 2;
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
 COALESCE((SELECT jsonb_object_agg(k,v) FROM jsonb_each(CASE WHEN jsonb_typeof(sr.extra_data)='object' THEN sr.extra_data ELSE '{}'::jsonb END) t(k,v) WHERE k IN ('check_count','guest_count','iiko_confirmed_empty','iiko_hour_checks_contribution','iiko_hour_discount_contribution','opening_hour','reported_discount','source_restaurant')),'{}'::jsonb) AS extra_data,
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
-- Synthetic source rows are inserted by fixture Python under postgres only.
