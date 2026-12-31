-- SYNTHETIC ONLY: never run in a restored/production database.
\set ON_ERROR_STOP on
DO $guard$
BEGIN
 IF current_database()<>'auth_public_acl_fixture' OR current_user<>'fixture_admin'
 OR current_setting('server_version_num')::integer<>170012 OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' THEN RAISE EXCEPTION 'fixture identity HOLD'; END IF;
END $guard$;
CREATE ROLE fixture_acl_legacy LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_acl_view_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_acl_login LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE fixture_acl_session LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
-- Simulate actual candidate default PUBLIC TEMP and a known existing consumer.
DO $$ BEGIN
 IF NOT has_database_privilege('fixture_acl_legacy',current_database(),'TEMP')
 OR NOT has_database_privilege('fixture_acl_login',current_database(),'TEMP')
 THEN RAISE EXCEPTION 'fixture requires inherited PUBLIC TEMP'; END IF;
END $$;
-- Synthetic, explicitly reviewed single-DB delta; no schema/function revoke.
GRANT TEMP ON DATABASE auth_public_acl_fixture TO fixture_acl_legacy;
REVOKE TEMP ON DATABASE auth_public_acl_fixture FROM PUBLIC;
-- Explicit role-scoped connection grant in this fixture database. Actual
-- target CONNECT boundary requires a reviewed local pg_hba rule, not this DDL.
REVOKE CONNECT ON DATABASE auth_public_acl_fixture FROM PUBLIC;
GRANT CONNECT ON DATABASE auth_public_acl_fixture TO fixture_acl_legacy,fixture_acl_login,fixture_acl_session;
GRANT USAGE ON SCHEMA public TO PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE TABLE public.users(user_id bigint PRIMARY KEY,login text,position text,
 is_super_admin boolean,is_admin boolean,is_fired boolean,is_blocked boolean,password_hash text,
 unrelated_private_fixture text);
INSERT INTO public.users VALUES
 (99,'owner99','Owner',true,true,false,false,'synthetic-only','never-expose'),
 (98,'other98','Owner',true,true,false,false,'synthetic-only','never-expose'),
 (97,NULL,'Owner',true,true,false,false,'synthetic-only','never-expose');
CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
INSERT INTO public.web_sessions VALUES ('synthetic-old',99,now());
CREATE TABLE public.control_checks(restaurant_key text,version_id bigint,guest_id bigint,
 completed_at timestamptz,guest_evidence_reviewed_at timestamptz,
 guest_evidence_reviewed_revision bigint,guest_evidence_revision bigint);
CREATE TABLE public.control_email_settings(id int,enabled bool,resubmit bool,rules jsonb);
CREATE TABLE public.restaurants(key text,name text,force_status text,territory_manager_id bigint);
CREATE TABLE public.control_template_versions(id bigint,definition jsonb);
INSERT INTO public.control_email_settings VALUES(1,true,true,'[{"email":"fixture@example.invalid","category":"all","scope":"all"}]');
INSERT INTO public.restaurants VALUES('own','Own','open',99);
INSERT INTO public.control_template_versions VALUES(1,'{"category":"checklist"}');
-- Ordinary PUBLIC invoker routines below are the exact definitions from
-- database/030_control_email.sql, 024_control_guest_report_review.sql,
-- 064_mobile_medbook_grants.sql and 066_mobile_medbook_flagged_specialist.sql.
CREATE OR REPLACE FUNCTION control_email_recipients(c control_checks, again BOOLEAN)
RETURNS TABLE(recipient TEXT) LANGUAGE sql STABLE AS $$
 SELECT DISTINCT rule->>'email'
 FROM control_email_settings s
 JOIN restaurants r ON r.key=($1).restaurant_key
 JOIN control_template_versions v ON v.id=($1).version_id
 CROSS JOIN LATERAL jsonb_array_elements(s.rules) rule
 WHERE s.id=1 AND s.enabled AND (NOT $2 OR s.resubmit)
 AND COALESCE(r.force_status,'open') <> 'closed'
 AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
 AND (rule->>'category'='all' OR rule->>'category'=COALESCE(v.definition->>'category','checklist'))
 AND (rule->>'scope'='all' OR (rule->>'scope'='restaurant' AND rule->>'restaurant_key'=r.key)
      OR (rule->>'scope'='territory' AND rule->>'manager_id'=r.territory_manager_id::text))
 AND rule->>'email' IS NOT NULL
$$;
CREATE OR REPLACE FUNCTION control_guest_evidence_public(c control_checks)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT (($1).guest_id IS NULL AND NOT EXISTS (
   SELECT 1 FROM control_template_versions v WHERE v.id=($1).version_id
   AND v.definition->>'category'='mystery_guest'
 )) OR (($1).completed_at IS NOT NULL AND ($1).guest_evidence_reviewed_at IS NOT NULL
       AND ($1).guest_evidence_reviewed_revision IS NOT DISTINCT FROM ($1).guest_evidence_revision);
$$;
CREATE OR REPLACE FUNCTION wokker_specialist_position(value TEXT) RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE AS $$
    SELECT lower(btrim(regexp_replace(coalesce(value,''), '\s+', ' ', 'g'))) = 'специалист по стандартам'
$$;
CREATE OR REPLACE FUNCTION wokker_medbook_flagged_policy_v1() RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE AS $$ SELECT true $$;
CREATE OR REPLACE FUNCTION wokker_medbook_grant_position_lock() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(764250964);
    RETURN NULL;
END $$;

-- Do not revoke PUBLIC EXECUTE or rewrite source functions. Existing
-- routines remain invoker; auth roles have no underlying app table grants.
GRANT USAGE ON SCHEMA public TO fixture_acl_view_owner;
GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,password_hash),
 UPDATE(user_id) ON public.users TO fixture_acl_view_owner;
CREATE SCHEMA central_pilot AUTHORIZATION fixture_acl_view_owner;
SET ROLE fixture_acl_view_owner;
CREATE VIEW central_pilot.auth_owner WITH (security_barrier=true) AS
 SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,password_hash,false AS lock_sentinel
 FROM public.users WHERE user_id=99 AND login IS NOT NULL AND btrim(login)<>''
 AND lower(login)=lower('owner99') AND is_super_admin IS TRUE AND is_admin IS NOT NULL
 AND is_fired IS FALSE AND is_blocked IS FALSE AND position IS NOT NULL
 AND lower(btrim(position))<>'тайный гость';
CREATE VIEW central_pilot.session_owner WITH (security_barrier=true) AS
 SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked
 FROM public.users WHERE user_id=99 AND login IS NOT NULL AND btrim(login)<>''
 AND lower(login)=lower('owner99') AND is_super_admin IS TRUE AND is_admin IS NOT NULL
 AND is_fired IS FALSE AND is_blocked IS FALSE AND position IS NOT NULL
 AND lower(btrim(position))<>'тайный гость';
CREATE TABLE central_pilot.web_sessions(token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
 user_id bigint NOT NULL CHECK(user_id=99),last_used_at timestamptz NOT NULL);
GRANT USAGE ON SCHEMA central_pilot TO fixture_acl_login,fixture_acl_session;
GRANT SELECT ON central_pilot.auth_owner TO fixture_acl_login;
GRANT UPDATE(lock_sentinel) ON central_pilot.auth_owner TO fixture_acl_login;
GRANT SELECT ON central_pilot.session_owner TO fixture_acl_session;
GRANT SELECT(token,user_id,last_used_at),INSERT(token,user_id,last_used_at),DELETE ON central_pilot.web_sessions TO fixture_acl_login;
GRANT SELECT(token,user_id,last_used_at),UPDATE(last_used_at),DELETE ON central_pilot.web_sessions TO fixture_acl_session;
RESET ROLE;
ALTER ROLE fixture_acl_login IN DATABASE auth_public_acl_fixture SET search_path TO pg_catalog,public,pg_temp;
ALTER ROLE fixture_acl_session IN DATABASE auth_public_acl_fixture SET search_path TO pg_catalog,public,pg_temp;
