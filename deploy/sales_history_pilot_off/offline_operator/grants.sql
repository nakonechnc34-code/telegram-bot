REVOKE ALL ON DATABASE sales_history_source_secondary FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE ROLE sales_history_extract NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO sales_history_extract;
GRANT SELECT(key,name,force_status) ON public.restaurants TO sales_history_extract;
GRANT SELECT(id,import_id,restaurant_key,sale_date,total_amount,payment_method,extra_data) ON public.sales_records TO sales_history_extract;
GRANT SELECT(id,restaurant_key,status,rows_count,processed_at) ON public.sales_imports TO sales_history_extract;
GRANT SELECT(restaurant_key,sale_date,import_id,fingerprint,observed_at) ON public.sales_iiko_snapshots TO sales_history_extract;
