-- OFFLINE REVERSAL ONLY. First lock LOGIN, stop the probe and prove its sessions ended.
-- Never terminate unknown sessions or use DROP OWNED/CASCADE to force deletion.
-- An unexpected dependency fails closed.
BEGIN;
REVOKE SELECT (key,name,force_status) ON public.restaurants FROM wokker_sales_preview_probe;
REVOKE SELECT (restaurant_key,iiko_name,iiko_code) ON public.restaurant_integrations FROM wokker_sales_preview_probe;
REVOKE SELECT (restaurant_key,mapping_sha256,reference_day,verified_at) ON public.sales_iiko_verified FROM wokker_sales_preview_probe;
REVOKE SELECT (restaurant_key,sale_date,fingerprint,observed_at) ON public.sales_iiko_snapshots FROM wokker_sales_preview_probe;
REVOKE SELECT (state,next_attempt) ON public.sales_iiko_schedule FROM wokker_sales_preview_probe;
REVOKE SELECT (scope,not_before) ON public.wokker_iiko_account_hold FROM wokker_sales_preview_probe;
REVOKE USAGE ON SCHEMA public FROM wokker_sales_preview_probe;
DO $$
BEGIN
    EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM wokker_sales_preview_probe',current_database());
END $$;
DROP ROLE wokker_sales_preview_probe;
COMMIT;
