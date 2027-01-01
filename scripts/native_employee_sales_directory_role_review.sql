-- OFF review-only role shape. Never apply automatically to a restored target.
-- Separate exact peer/HBA/ACL review and actual owner approval required.
-- Transaction always rolls back; no global PUBLIC privilege edits.
BEGIN;
DO $guard$
BEGIN
 IF current_database()<>'postgres' OR current_setting('server_version_num')<>'170012'
    OR inet_server_addr() IS NOT NULL OR current_setting('port')<>'55432'
    OR EXISTS (SELECT FROM pg_roles WHERE rolname='wokker_native_employee_sales_directory') THEN
   RAISE EXCEPTION 'directory_role_review_hold';
 END IF;
 IF NOT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='restaurants' AND c.relkind='r') THEN
   RAISE EXCEPTION 'directory_role_review_hold';
 END IF;
END $guard$;
CREATE ROLE wokker_native_employee_sales_directory NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 2;
GRANT CONNECT ON DATABASE postgres TO wokker_native_employee_sales_directory;
GRANT USAGE ON SCHEMA public TO wokker_native_employee_sales_directory;
GRANT SELECT(key,name,force_status,territory_manager_id) ON public.restaurants TO wokker_native_employee_sales_directory;
ALTER ROLE wokker_native_employee_sales_directory SET default_transaction_read_only=on;
-- No broader PUBLIC change if inherited rights fail the runtime preflight.
ROLLBACK;
