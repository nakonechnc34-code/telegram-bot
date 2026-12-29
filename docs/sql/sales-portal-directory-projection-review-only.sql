-- REVIEW ONLY. Never an app startup migration. Separate operator/approval.
-- Role names must be absent; no automatic LOGIN/credentials or PUBLIC revokes.
BEGIN;
CREATE ROLE wokker_sales_portal_directory_storage NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
CREATE ROLE wokker_sales_portal_directory_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
GRANT USAGE ON SCHEMA public TO wokker_sales_portal_directory_storage;
GRANT SELECT(key,name,address,force_status,territory_manager_id,sort) ON public.restaurants TO wokker_sales_portal_directory_storage;
GRANT SELECT(user_id,position,full_name) ON public.users TO wokker_sales_portal_directory_storage;
CREATE SCHEMA wokker_sales_portal_directory_v1 AUTHORIZATION wokker_sales_portal_directory_storage;
REVOKE ALL ON SCHEMA wokker_sales_portal_directory_v1 FROM PUBLIC;
SET LOCAL ROLE wokker_sales_portal_directory_storage;
CREATE VIEW wokker_sales_portal_directory_v1.visible_restaurants WITH(security_barrier=true) AS
 SELECT r.key,r.name,r.address,
 CASE WHEN lower(btrim(COALESCE(u.position,'')))='тайный гость' THEN NULL ELSE r.territory_manager_id END AS territory_manager_id,
 CASE WHEN lower(btrim(COALESCE(u.position,'')))='тайный гость' THEN NULL ELSE u.full_name END AS territory_manager_name,
 r.sort
 FROM public.restaurants r LEFT JOIN public.users u ON u.user_id=r.territory_manager_id
 WHERE lower(btrim(COALESCE(r.force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
 AND lower(btrim(r.key))<>'office' AND lower(translate(btrim(r.name),'ОФИС','офис'))<>'офис';
REVOKE ALL ON wokker_sales_portal_directory_v1.visible_restaurants FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_sales_portal_directory_v1 TO wokker_sales_portal_directory_runtime;
GRANT SELECT ON wokker_sales_portal_directory_v1.visible_restaurants TO wokker_sales_portal_directory_runtime;
RESET ROLE;
COMMIT;
