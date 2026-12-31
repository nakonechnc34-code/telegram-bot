-- SYNTHETIC ONLY, never execute in a restored/production database.
\set ON_ERROR_STOP on
DO $guard$
BEGIN
 IF current_database()<>'auth_view_no_rls_fixture' OR current_user<>'fixture_admin'
 OR current_setting('server_version_num')::integer<>170012 OR inet_server_addr() IS NOT NULL
 THEN RAISE EXCEPTION 'fixture identity HOLD'; END IF;
END $guard$;
CREATE ROLE fixture_norls_view_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_norls_runtime LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_norls_module LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
REVOKE ALL ON DATABASE auth_view_no_rls_fixture FROM PUBLIC;
GRANT CONNECT ON DATABASE auth_view_no_rls_fixture TO fixture_norls_runtime;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE TABLE public.users(user_id bigint PRIMARY KEY,login text NOT NULL,position text,
 is_super_admin boolean,is_admin boolean,is_fired boolean,is_blocked boolean,permissions jsonb,
 restaurant_key text,additional_restaurant_keys text[],office_employee boolean,password_hash text,
 unrelated_private_fixture text);
CREATE UNIQUE INDEX users_login_lower ON public.users(lower(login));
CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
INSERT INTO public.users VALUES
 (99,'own99','Owner',true,true,false,false,'{}','own',ARRAY['own'],false,'synthetic-only','never-expose'),
 (98,'oth98','Owner',true,true,false,false,'{}','other',ARRAY['other'],false,'synthetic-only','never-expose');
INSERT INTO public.web_sessions VALUES ('synthetic-old',99,now());
-- Existing base RLS remains OFF, owner remains fixture_admin. Existing
-- user triggers throw if an unexpected INSERT/UPDATE/DELETE occurs.
CREATE FUNCTION public.fixture_no_user_write() RETURNS trigger LANGUAGE plpgsql
AS $$ BEGIN RAISE EXCEPTION 'unexpected users write'; END $$;
CREATE TRIGGER fixture_users_before_update BEFORE UPDATE ON public.users
 FOR EACH ROW EXECUTE FUNCTION public.fixture_no_user_write();
CREATE TRIGGER fixture_users_after_update AFTER UPDATE ON public.users
 FOR EACH ROW EXECUTE FUNCTION public.fixture_no_user_write();
CREATE TRIGGER fixture_users_no_insert_delete BEFORE INSERT OR DELETE ON public.users
 FOR EACH ROW EXECUTE FUNCTION public.fixture_no_user_write();
-- No RLS, base owner, trigger or existing session changes after this baseline.
GRANT USAGE ON SCHEMA public TO fixture_norls_view_owner;
GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,permissions,
 restaurant_key,additional_restaurant_keys,office_employee,password_hash),
 UPDATE(user_id) ON public.users TO fixture_norls_view_owner;
CREATE SCHEMA central_pilot AUTHORIZATION fixture_norls_view_owner;
SET ROLE fixture_norls_view_owner;
CREATE VIEW central_pilot.users WITH (security_barrier=true) AS
 SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,permissions,
 restaurant_key,additional_restaurant_keys,office_employee,password_hash,false AS lock_sentinel
 FROM public.users WHERE user_id=99 AND is_super_admin IS TRUE AND is_fired IS FALSE
 AND is_blocked IS FALSE AND position IS NOT NULL AND lower(btrim(position))<>'тайный гость';
CREATE TABLE central_pilot.web_sessions(token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
 user_id bigint NOT NULL CHECK(user_id=99),last_used_at timestamptz NOT NULL);
GRANT USAGE ON SCHEMA central_pilot TO fixture_norls_runtime;
GRANT SELECT ON central_pilot.users,central_pilot.web_sessions TO fixture_norls_runtime;
GRANT UPDATE(lock_sentinel) ON central_pilot.users TO fixture_norls_runtime;
GRANT INSERT(token,user_id,last_used_at),UPDATE(last_used_at),DELETE ON central_pilot.web_sessions TO fixture_norls_runtime;
RESET ROLE;
ALTER ROLE fixture_norls_runtime IN DATABASE auth_view_no_rls_fixture SET search_path TO central_pilot,pg_catalog;
