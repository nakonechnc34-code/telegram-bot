-- REVIEW ONLY. Not in database/ startup, must NOT execute automatically.
-- Requires explicit owner approval, inventory of PUBLIC/default ACL/RLS,
-- separate operator with exact CREATE ROLE/schema and base-column grant scope.
-- Existing names must be absent; no IF EXISTS/role replacement/credential.
BEGIN;
CREATE ROLE wokker_control_archive_storage NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
CREATE ROLE wokker_control_archive_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
GRANT USAGE ON SCHEMA public TO wokker_control_archive_storage;
GRANT SELECT(key,name,force_status,territory_manager_id) ON public.restaurants TO wokker_control_archive_storage;
GRANT SELECT(id,restaurant_key,completed_at,score,guest_id,report_state,version_id) ON public.control_checks TO wokker_control_archive_storage;
GRANT SELECT(id,definition) ON public.control_template_versions TO wokker_control_archive_storage;
CREATE SCHEMA wokker_control_archive_v1 AUTHORIZATION wokker_control_archive_storage;
REVOKE ALL ON SCHEMA wokker_control_archive_v1 FROM PUBLIC;
SET LOCAL ROLE wokker_control_archive_storage;
CREATE VIEW wokker_control_archive_v1.visible_restaurants WITH(security_barrier=true) AS
 SELECT r.key,r.name,CASE WHEN r.territory_manager_id IS NULL THEN NULL
    ELSE dense_rank() OVER(ORDER BY r.territory_manager_id) END AS opaque_group
 FROM public.restaurants r
 WHERE lower(btrim(COALESCE(r.force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
 AND lower(btrim(r.key)) <> 'office' AND lower(translate(btrim(r.name),'ОФИС','офис')) <> 'офис';
CREATE VIEW wokker_control_archive_v1.visible_checks WITH(security_barrier=true) AS
 SELECT c.id,c.restaurant_key,c.completed_at,c.score,(c.guest_id IS NOT NULL OR v.definition->>'category'='mystery_guest') AS guest
 FROM public.control_checks c JOIN public.control_template_versions v ON v.id=c.version_id
 JOIN public.restaurants r ON r.key=c.restaurant_key
 WHERE lower(btrim(COALESCE(r.force_status,'open'))) NOT IN ('closed','temporarily_closed','temporary_closed')
 AND lower(btrim(r.key)) <> 'office' AND lower(translate(btrim(r.name),'ОФИС','офис')) <> 'офис'
 AND c.completed_at IS NOT NULL AND c.report_state='active'
 AND v.definition->>'category' IN ('audit','checklist','mystery_guest');
REVOKE ALL ON wokker_control_archive_v1.visible_restaurants,wokker_control_archive_v1.visible_checks FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_control_archive_v1 TO wokker_control_archive_runtime;
GRANT SELECT ON wokker_control_archive_v1.visible_restaurants,wokker_control_archive_v1.visible_checks TO wokker_control_archive_runtime;
RESET ROLE;
-- Explicit LOGIN and dedicated secret via separately approved credential setup.
-- Do not revoke global PUBLIC/TEMP/EXECUTE or bypass RLS as a shortcut.
-- If effective permissions do not pass runtime qualification, HOLD.
COMMIT;
