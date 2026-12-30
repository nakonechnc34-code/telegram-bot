-- Only the isolated template clone from this one opt-in Compose run.
DO $$ BEGIN
 IF current_database()<>'wokker_sales_fence_lab' OR current_user<>'fixture_admin'
   OR current_setting('server_version_num')::int/10000<>17 THEN RAISE EXCEPTION 'fixture refused'; END IF;
END $$;
CREATE ROLE sales_fence_lab_owner NOLOGIN;
GRANT CREATE ON DATABASE wokker_sales_fence_lab TO sales_fence_lab_owner;
GRANT USAGE,CREATE ON SCHEMA public TO sales_fence_lab_owner;
ALTER TABLE public.sales_records OWNER TO sales_fence_lab_owner;
ALTER TABLE public.sales_iiko_snapshots OWNER TO sales_fence_lab_owner;
ALTER TABLE public.sales_order_type_settings OWNER TO sales_fence_lab_owner;
SET ROLE sales_fence_lab_owner;
