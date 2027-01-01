-- SYNTHETIC ONLY: candidate function-scoped employee auth; not a stage/apply migration.
\set ON_ERROR_STOP on
DO $$ BEGIN
 IF current_user<>'fixture_admin' OR current_database()<>'postgres'
 OR current_setting('server_version_num')<>'170012' OR current_setting('listen_addresses')<>'' OR inet_server_addr() IS NOT NULL
 THEN RAISE EXCEPTION 'fixture identity HOLD'; END IF;
END $$;
REVOKE TEMP ON DATABASE postgres FROM PUBLIC;
CREATE ROLE fixture_employee_auth_owner NOLOGIN NOINHERIT;
CREATE ROLE fixture_employee_session_owner NOLOGIN NOINHERIT;
CREATE ROLE fixture_employee_login LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE fixture_employee_session LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE TABLE public.users(user_id bigint PRIMARY KEY,login text,full_name text,position text,
 is_admin bool,is_super_admin bool,is_fired bool,is_blocked bool,permissions jsonb,
 restaurant_key text,additional_restaurant_keys text[],office_employee bool,password_hash text,unrelated_fixture text);
CREATE TABLE public.web_sessions(token text);
INSERT INTO public.web_sessions VALUES ('legacy-only');
CREATE TABLE public.business_fixture(id int);
CREATE SCHEMA central_employee;
CREATE TABLE central_employee.web_sessions(token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
 user_id bigint NOT NULL,last_used_at timestamptz NOT NULL);
GRANT USAGE,CREATE ON SCHEMA central_employee TO fixture_employee_auth_owner,fixture_employee_session_owner;
GRANT USAGE ON SCHEMA public TO fixture_employee_auth_owner,fixture_employee_session_owner;
GRANT SELECT(user_id,login,position,is_admin,is_super_admin,is_fired,is_blocked,password_hash),UPDATE(user_id)
 ON public.users TO fixture_employee_auth_owner;
GRANT SELECT(user_id,login,full_name,position,is_admin,is_super_admin,is_fired,is_blocked,permissions,
 restaurant_key,additional_restaurant_keys,office_employee),UPDATE(user_id)
 ON public.users TO fixture_employee_session_owner;
GRANT SELECT(token),INSERT(token,user_id,last_used_at),DELETE ON central_employee.web_sessions TO fixture_employee_auth_owner;
GRANT SELECT,UPDATE(last_used_at),DELETE ON central_employee.web_sessions TO fixture_employee_session_owner;

SET ROLE fixture_employee_auth_owner;
CREATE FUNCTION central_employee.login_lookup(p_login text)
RETURNS TABLE(user_id bigint,password_hash text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT u.user_id,u.password_hash FROM public.users u
 WHERE p_login ~ '^[a-z]{3}[0-9]{2}$' AND lower(u.login)=p_login
 AND btrim(u.login)=u.login AND u.is_fired IS FALSE AND u.is_blocked IS FALSE
 AND u.is_admin IS NOT NULL AND u.is_super_admin IS NOT NULL
 AND u.position IS NOT NULL AND btrim(u.position)<>'' AND lower(btrim(u.position))<>'тайный гость'
 AND (SELECT count(*) FROM public.users x WHERE lower(x.login)=p_login)=1
$$;
CREATE FUNCTION central_employee.rotate_session(p_uid bigint,p_verifier text,p_previous text,p_key text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE canonical text;
BEGIN
 IF p_uid IS NULL OR p_uid<=0 OR p_verifier IS NULL OR p_key IS NULL OR p_key !~ '^[0-9a-f]{64}$'
 OR (p_previous IS NOT NULL AND p_previous !~ '^[0-9a-f]{64}$') OR p_key=p_previous
 THEN RETURN false; END IF;
 SELECT lower(u.login) INTO canonical FROM public.users u
 WHERE u.user_id=p_uid AND u.password_hash=p_verifier AND u.login IS NOT NULL
 AND btrim(u.login)=u.login AND lower(u.login)~'^[a-z]{3}[0-9]{2}$'
 AND u.is_fired IS FALSE AND u.is_blocked IS FALSE AND u.is_admin IS NOT NULL AND u.is_super_admin IS NOT NULL
 AND u.position IS NOT NULL AND btrim(u.position)<>'' AND lower(btrim(u.position))<>'тайный гость'
 FOR UPDATE;
 IF NOT FOUND OR (SELECT count(*) FROM public.users x WHERE lower(x.login)=canonical)<>1 THEN RETURN false; END IF;
 INSERT INTO central_employee.web_sessions(token,user_id,last_used_at) VALUES(p_key,p_uid,pg_catalog.now());
 IF p_previous IS NOT NULL THEN DELETE FROM central_employee.web_sessions s WHERE s.token=p_previous; END IF;
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION central_employee.login_lookup(text),central_employee.rotate_session(bigint,text,text,text) FROM PUBLIC;
RESET ROLE;

SET ROLE fixture_employee_session_owner;
CREATE FUNCTION central_employee.resolve_session(p_key text)
RETURNS TABLE(user_id bigint,login text,full_name text,"position" text,is_admin boolean,is_super_admin boolean,
 is_fired boolean,is_blocked boolean,permissions jsonb,restaurant_key text,additional_restaurant_keys text[],office_employee boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE uid bigint; canonical text;
BEGIN
 IF p_key IS NULL OR p_key !~ '^[0-9a-f]{64}$' THEN RETURN; END IF;
 -- Lock order user row then session row; concurrent role/credential edits revoke
 -- private sessions in their own transaction without exposing a verifier.
 SELECT s.user_id INTO uid FROM central_employee.web_sessions s WHERE s.token=p_key
 AND s.last_used_at>pg_catalog.now()-interval '30 days';
 IF NOT FOUND THEN RETURN; END IF;
 SELECT lower(u.login) INTO canonical FROM public.users u WHERE u.user_id=uid
 AND u.login IS NOT NULL AND btrim(u.login)=u.login AND lower(u.login)~'^[a-z]{3}[0-9]{2}$'
 AND u.is_fired IS FALSE AND u.is_blocked IS FALSE AND u.is_admin IS NOT NULL AND u.is_super_admin IS NOT NULL
 AND u.position IS NOT NULL AND btrim(u.position)<>'' AND lower(btrim(u.position))<>'тайный гость'
 FOR SHARE;
 IF NOT FOUND OR (SELECT count(*) FROM public.users x WHERE lower(x.login)=canonical)<>1 THEN RETURN; END IF;
 UPDATE central_employee.web_sessions s SET last_used_at=pg_catalog.now() WHERE s.token=p_key
 AND s.user_id=uid AND s.last_used_at>pg_catalog.now()-interval '30 days';
 IF NOT FOUND THEN RETURN; END IF;
 RETURN QUERY SELECT u.user_id,u.login,u.full_name,u.position,u.is_admin,u.is_super_admin,
 u.is_fired,u.is_blocked,u.permissions,u.restaurant_key,u.additional_restaurant_keys,u.office_employee
 FROM public.users u WHERE u.user_id=uid;
END $$;
CREATE FUNCTION central_employee.logout_session(p_key text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF p_key IS NOT NULL AND p_key ~ '^[0-9a-f]{64}$' THEN
  DELETE FROM central_employee.web_sessions s WHERE s.token=p_key;
 END IF;
END $$;
CREATE FUNCTION central_employee.revoke_changed_staff()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE old_login text; new_login text;
BEGIN
 IF TG_TABLE_SCHEMA<>'public' OR TG_TABLE_NAME<>'users' OR TG_LEVEL<>'ROW'
 OR TG_OP NOT IN ('INSERT','UPDATE','DELETE') THEN RAISE EXCEPTION 'INVALID_EMPLOYEE_TRIGGER'; END IF;
 IF TG_OP<>'INSERT' THEN
  old_login=lower(OLD.login);
  DELETE FROM central_employee.web_sessions s WHERE s.user_id=OLD.user_id;
 END IF;
 IF TG_OP<>'DELETE' THEN
  new_login=lower(NEW.login);
  DELETE FROM central_employee.web_sessions s WHERE s.user_id=NEW.user_id;
 END IF;
 -- Duplicate insert/change revokes both matching canonical identities,
 -- including duplicates that happen to be inactive.
 DELETE FROM central_employee.web_sessions s USING public.users u
 WHERE s.user_id=u.user_id AND (lower(u.login)=old_login OR lower(u.login)=new_login);
 RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION central_employee.resolve_session(text),central_employee.logout_session(text),
 central_employee.revoke_changed_staff() FROM PUBLIC;
RESET ROLE;
REVOKE CREATE ON SCHEMA central_employee FROM fixture_employee_auth_owner,fixture_employee_session_owner;
GRANT USAGE ON SCHEMA central_employee TO fixture_employee_login,fixture_employee_session;
GRANT EXECUTE ON FUNCTION central_employee.login_lookup(text),central_employee.rotate_session(bigint,text,text,text)
 TO fixture_employee_login;
GRANT EXECUTE ON FUNCTION central_employee.resolve_session(text),central_employee.logout_session(text)
 TO fixture_employee_session;
CREATE TRIGGER fixture_native_employee_revoke AFTER INSERT OR UPDATE OF login,password_hash,position,is_admin,is_super_admin,
 is_fired,is_blocked,permissions,restaurant_key,additional_restaurant_keys,office_employee OR DELETE ON public.users
 FOR EACH ROW EXECUTE FUNCTION central_employee.revoke_changed_staff();
