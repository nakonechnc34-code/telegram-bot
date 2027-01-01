-- Production candidate OFF stage only. No HBA, LOGIN, provider, old sessions or password writes.
\set ON_ERROR_STOP on
\set VERBOSITY terse
\if :{?mode}
\else
\set mode review
\endif
\if :{?approved_plan_pin}
\else
\set approved_plan_pin ''
\endif
\if :{?approval_receipt_pin}
\else
\set approval_receipt_pin ''
\endif
SELECT :'mode'='review' AS review_mode, :'mode'='stage' AS stage_mode \gset
\if :review_mode
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\elif :stage_mode
BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE;
SELECT pg_advisory_xact_lock(20471919,1006);
LOCK TABLE public.users IN SHARE ROW EXCLUSIVE MODE;
\else
DO $$ BEGIN RAISE EXCEPTION 'EMPLOYEE_STAGE_HOLD_MODE'; END $$;
\endif
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='15s';
SET LOCAL lock_timeout='3s';
SET LOCAL row_security=off;
SELECT set_config('wokker_employee.dir',:'target_data_dir',true) AS zzdir,
set_config('wokker_employee.oid',:'target_db_oid',true) AS zzoid,
set_config('wokker_employee.sys',:'target_system_id',true) AS zzsys,
set_config('wokker_employee.owner_smoke',:'owner_smoke_pin',true) AS zzsmoke,
set_config('wokker_employee.source',:'source_pin',true) AS zzsource,
set_config('wokker_employee.approved',:'approved_plan_pin',true) AS zzapproved,
set_config('wokker_employee.approval_receipt',:'approval_receipt_pin',true) AS zzreceipt \gset
DO $guard$
BEGIN
 IF current_user<>'postgres' OR current_database()<>'postgres'
 OR current_setting('server_version_num')<>'170012'
 OR current_setting('port')<>'55432' OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' OR current_setting('unix_socket_directories')<>'/mnt/wokker-db-secure/socket'
 OR current_setting('data_directory')<>'/mnt/wokker-db-secure/pgdata'
 OR current_setting('data_directory')<>current_setting('wokker_employee.dir')
 OR (SELECT oid::text FROM pg_database WHERE datname=current_database())<>current_setting('wokker_employee.oid')
 OR (SELECT system_identifier::text FROM pg_control_system())<>current_setting('wokker_employee.sys')
 OR NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)
 OR EXISTS(SELECT 1 FROM unnest(ARRAY['owner_smoke','source']) k WHERE current_setting('wokker_employee.'||k)!~'^[0-9a-f]{64}$' OR current_setting('wokker_employee.'||k)=repeat('0',64))
 THEN RAISE EXCEPTION 'EMPLOYEE_STAGE_HOLD_IDENTITY'; END IF;
 IF to_regnamespace('central_employee') IS NOT NULL OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname LIKE 'wokker_native_employee_%')
 OR to_regclass('central_pilot.owner_binding') IS NULL OR to_regclass('central_pilot.web_sessions') IS NULL
 OR (SELECT count(*) FROM central_pilot.owner_binding WHERE active)<>1 OR EXISTS(SELECT 1 FROM central_pilot.web_sessions)
 OR EXISTS(SELECT 1 FROM pg_stat_activity WHERE usename IN ('wokker_native_pilot_login','wokker_native_pilot_session'))
 OR (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.users'::regclass AND tgname='central_pilot_owner_revoke' AND NOT tgisinternal)<>1
 OR EXISTS(SELECT 1 FROM pg_class WHERE oid='public.users'::regclass AND (relrowsecurity OR relforcerowsecurity))
 OR EXISTS(SELECT 1 FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.datname=current_database() AND a.grantee=0 AND a.privilege_type='TEMPORARY')
 THEN RAISE EXCEPTION 'EMPLOYEE_STAGE_HOLD_OWNER_OR_CATALOG'; END IF;
 IF (SELECT count(*) FROM pg_attribute WHERE attrelid='public.users'::regclass AND NOT attisdropped AND attnum>0 AND
 ((attname='user_id' AND atttypid IN ('bigint'::regtype,'integer'::regtype))
 OR (attname IN ('login','full_name','position','restaurant_key','password_hash') AND atttypid IN ('text'::regtype,'varchar'::regtype))
 OR (attname IN ('is_admin','is_super_admin','is_fired','is_blocked','office_employee') AND atttypid='boolean'::regtype)
 OR (attname='permissions' AND atttypid='jsonb'::regtype)
 OR (attname='additional_restaurant_keys' AND atttypid IN ('text[]'::regtype,'varchar[]'::regtype))))<>13
 THEN RAISE EXCEPTION 'EMPLOYEE_STAGE_HOLD_COLUMN_TYPES'; END IF;
END $guard$;
-- Exact metadata digest, no raw employee values / passwords / credentials.
WITH lines AS (
 SELECT 'db|'||oid||'|'||datdba||'|'||coalesce(datacl::text,'') AS s FROM pg_database WHERE datname=current_database()
 UNION ALL SELECT 'schema|'||oid||'|'||nspowner||'|'||coalesce(nspacl::text,'') FROM pg_namespace WHERE nspname IN ('public','central_pilot')
 UNION ALL SELECT 'table|'||oid||'|'||relowner||'|'||coalesce(relacl::text,'')||'|'||relrowsecurity||'|'||relforcerowsecurity FROM pg_class WHERE oid IN ('public.users'::regclass,'public.web_sessions'::regclass)
 UNION ALL SELECT 'col|'||attrelid||'|'||attnum||'|'||attname||'|'||atttypid||'|'||attnotnull||'|'||coalesce(attacl::text,'') FROM pg_attribute WHERE attrelid IN ('public.users'::regclass,'public.web_sessions'::regclass) AND attnum>0 AND NOT attisdropped
 UNION ALL SELECT 'trigger|'||oid||'|'||pg_get_triggerdef(oid)||'|'||tgenabled::text||'|'||pg_get_functiondef(tgfoid) FROM pg_trigger WHERE tgrelid IN ('public.users'::regclass,'public.web_sessions'::regclass) AND NOT tgisinternal
 UNION ALL SELECT 'role|'||oid||'|'||rolname||'|'||rolsuper||'|'||rolinherit||'|'||rolcreaterole||'|'||rolcreatedb||'|'||rolcanlogin||'|'||rolreplication||'|'||rolbypassrls||'|'||rolconnlimit FROM pg_roles
 UNION ALL SELECT 'member|'||roleid||'|'||member||'|'||grantor||'|'||admin_option||'|'||inherit_option||'|'||set_option FROM pg_auth_members
 UNION ALL SELECT 'anchor|'||current_setting('wokker_employee.owner_smoke')||'|'||current_setting('wokker_employee.source')||'|'||current_setting('wokker_employee.sys')
)
SELECT encode(sha256(convert_to(string_agg(s,E'\n' ORDER BY s COLLATE "C"),'UTF8')),'hex') AS plan_pin FROM lines \gset
SELECT 'EMPLOYEE_STAGE_PLAN_SHA256='||:'plan_pin';
\if :review_mode
SELECT 'EMPLOYEE_STAGE_REVIEW_OK_NO_DDL';
ROLLBACK;
\else
SELECT set_config('wokker_employee.actual_plan',:'plan_pin',true) AS zzplan \gset
DO $$ BEGIN
 IF current_setting('wokker_employee.approved')<>current_setting('wokker_employee.actual_plan')
 OR current_setting('wokker_employee.approval_receipt') !~ '^[0-9a-f]{64}$'
 OR current_setting('wokker_employee.approval_receipt')=repeat('0',64)
 THEN RAISE EXCEPTION 'EMPLOYEE_STAGE_HOLD_EXACT_APPROVAL'; END IF;
END $$;
CREATE ROLE wokker_native_employee_auth_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_native_employee_session_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_native_employee_login NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_native_employee_session NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE SCHEMA central_employee;
REVOKE ALL ON SCHEMA central_employee FROM PUBLIC;
CREATE TABLE central_employee.web_sessions(token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
 user_id bigint NOT NULL,last_used_at timestamptz NOT NULL);
GRANT USAGE,CREATE ON SCHEMA central_employee TO wokker_native_employee_auth_owner,wokker_native_employee_session_owner;
GRANT USAGE ON SCHEMA public TO wokker_native_employee_auth_owner,wokker_native_employee_session_owner;
GRANT SELECT(user_id,login,position,is_admin,is_super_admin,is_fired,is_blocked,password_hash),UPDATE(user_id)
 ON public.users TO wokker_native_employee_auth_owner;
GRANT SELECT(user_id,login,full_name,position,is_admin,is_super_admin,is_fired,is_blocked,permissions,
 restaurant_key,additional_restaurant_keys,office_employee),UPDATE(user_id)
 ON public.users TO wokker_native_employee_session_owner;
GRANT SELECT(token),INSERT(token,user_id,last_used_at),DELETE ON central_employee.web_sessions TO wokker_native_employee_auth_owner;
GRANT SELECT,UPDATE(last_used_at),DELETE ON central_employee.web_sessions TO wokker_native_employee_session_owner;

SET ROLE wokker_native_employee_auth_owner;
CREATE FUNCTION central_employee.login_lookup(p_login text)
RETURNS TABLE(user_id bigint,password_hash text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT u.user_id::bigint,u.password_hash::text FROM public.users u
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

SET ROLE wokker_native_employee_session_owner;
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
 RETURN QUERY SELECT u.user_id::bigint,u.login::text,u.full_name::text,u.position::text,u.is_admin,u.is_super_admin,
 u.is_fired,u.is_blocked,u.permissions::jsonb,u.restaurant_key::text,u.additional_restaurant_keys::text[],u.office_employee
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
REVOKE CREATE ON SCHEMA central_employee FROM wokker_native_employee_auth_owner,wokker_native_employee_session_owner;
GRANT USAGE ON SCHEMA central_employee TO wokker_native_employee_login,wokker_native_employee_session;
GRANT EXECUTE ON FUNCTION central_employee.login_lookup(text),central_employee.rotate_session(bigint,text,text,text)
 TO wokker_native_employee_login;
GRANT EXECUTE ON FUNCTION central_employee.resolve_session(text),central_employee.logout_session(text)
 TO wokker_native_employee_session;
CREATE TRIGGER central_native_employee_revoke AFTER INSERT OR UPDATE OF login,password_hash,position,is_admin,is_super_admin,
 is_fired,is_blocked,permissions,restaurant_key,additional_restaurant_keys,office_employee OR DELETE ON public.users
 FOR EACH ROW EXECUTE FUNCTION central_employee.revoke_changed_staff();
DO $post$ BEGIN
 IF (SELECT count(*) FROM pg_authid WHERE rolname LIKE 'wokker_native_employee_%' AND NOT (rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolcanlogin OR rolreplication OR rolbypassrls) AND rolconnlimit=0 AND rolpassword IS NULL)<>4
 OR EXISTS(SELECT 1 FROM central_employee.web_sessions)
 OR EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='central_employee' AND (NOT p.prosecdef OR EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE')))
 OR (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='central_employee')<>5
 OR EXISTS(SELECT 1 FROM pg_roles r CROSS JOIN pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE r.rolname IN ('wokker_native_employee_login','wokker_native_employee_session') AND n.nspname IN ('public','central_employee','central_pilot') AND c.relkind IN ('r','p','v','m','f') AND (has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
 THEN RAISE EXCEPTION 'EMPLOYEE_STAGE_HOLD_POST'; END IF;
END $post$;
COMMIT;
SELECT 'EMPLOYEE_STAGE_APPLIED_OFF_FOUR_NOLOGIN_NO_HBA';
\endif
