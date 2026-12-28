-- OFFLINE PLAN ONLY; exact dedicated diagnostic LOGIN, no startup migration.
-- Must only be run by an independently authorized owner after ACL inventory.
-- This file intentionally creates NOLOGIN. A duplicate role aborts everything.
BEGIN;
CREATE ROLE wokker_sales_preview_probe NOLOGIN NOINHERIT NOSUPERUSER
    NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
ALTER ROLE wokker_sales_preview_probe SET search_path TO public;
ALTER ROLE wokker_sales_preview_probe SET default_transaction_read_only TO on;
ALTER ROLE wokker_sales_preview_probe SET default_transaction_isolation TO 'repeatable read';
ALTER ROLE wokker_sales_preview_probe SET statement_timeout TO '2s';
ALTER ROLE wokker_sales_preview_probe SET lock_timeout TO '1s';
DO $$
BEGIN
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO wokker_sales_preview_probe',current_database());
END $$;
GRANT USAGE ON SCHEMA public TO wokker_sales_preview_probe;
GRANT SELECT (key,name,force_status) ON public.restaurants TO wokker_sales_preview_probe;
GRANT SELECT (restaurant_key,iiko_name,iiko_code) ON public.restaurant_integrations TO wokker_sales_preview_probe;
GRANT SELECT (restaurant_key,mapping_sha256,reference_day,verified_at) ON public.sales_iiko_verified TO wokker_sales_preview_probe;
GRANT SELECT (restaurant_key,sale_date,fingerprint,observed_at) ON public.sales_iiko_snapshots TO wokker_sales_preview_probe;
GRANT SELECT (state,next_attempt) ON public.sales_iiko_schedule TO wokker_sales_preview_probe;
GRANT SELECT (scope,not_before) ON public.wokker_iiko_account_hold TO wokker_sales_preview_probe;
-- No guard schema assumed or provisioned: separate plan #767/#774.
-- Never grant on an absent/mismatched schema or bypass RLS.
COMMIT;
