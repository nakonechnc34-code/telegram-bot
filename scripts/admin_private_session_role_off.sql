-- OFF Admin identity-only session role. No new account/session store or LOGIN.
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
SELECT pg_advisory_xact_lock(20471919,1178);
\else
DO $$ BEGIN RAISE EXCEPTION 'ADMIN_SESSION_HOLD_MODE'; END $$;
\endif
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='15s';
SET LOCAL lock_timeout='3s';
SELECT set_config('wokker_admin.dir',:'target_data_dir',true) AS zzdir,
 set_config('wokker_admin.oid',:'target_db_oid',true) AS zzoid,
 set_config('wokker_admin.sys',:'target_system_id',true) AS zzsys,
 set_config('wokker_admin.source',:'source_pin',true) AS zzsrc,
 set_config('wokker_admin.approved',:'approved_plan_pin',true) AS zzapproved,
 set_config('wokker_admin.receipt',:'approval_receipt_pin',true) AS zzreceipt \gset
DO $guard$
BEGIN
 IF current_user<>'postgres' OR current_database()<>'postgres'
 OR current_setting('server_version_num')<>'170012'
 OR current_setting('port')<>'55432' OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' OR current_setting('unix_socket_directories')<>'/mnt/wokker-db-secure/socket'
 OR current_setting('data_directory')<>'/mnt/wokker-db-secure/pgdata'
 OR current_setting('data_directory')<>current_setting('wokker_admin.dir')
 OR (SELECT oid::text FROM pg_database WHERE datname=current_database())<>current_setting('wokker_admin.oid')
 OR (SELECT system_identifier::text FROM pg_control_system())<>current_setting('wokker_admin.sys')
 OR current_setting('wokker_admin.source')!~'^[0-9a-f]{64}$' OR current_setting('wokker_admin.source')=repeat('0',64)
 THEN RAISE EXCEPTION 'ADMIN_SESSION_HOLD_IDENTITY'; END IF;
 IF EXISTS(SELECT FROM pg_roles WHERE rolname='wokker_native_admin_session')
 OR NOT EXISTS(SELECT FROM pg_proc f JOIN pg_roles r ON r.oid=f.proowner
   WHERE f.oid=to_regprocedure('central_employee.resolve_session(text)') AND f.prosecdef
    AND r.rolname='wokker_native_employee_session_owner')
 OR EXISTS(SELECT FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
   WHERE d.datname=current_database() AND a.grantee=0 AND a.privilege_type='TEMPORARY')
 THEN RAISE EXCEPTION 'ADMIN_SESSION_HOLD_EXISTING_AUTH'; END IF;
END $guard$;
SELECT encode(sha256(convert_to(jsonb_build_object(
 'target',current_setting('wokker_admin.sys'),'oid',current_setting('wokker_admin.oid'),'source',current_setting('wokker_admin.source'),
 'resolver',pg_get_functiondef('central_employee.resolve_session(text)'::regprocedure),
 'acl',(SELECT coalesce(proacl::text,'') FROM pg_proc WHERE oid='central_employee.resolve_session(text)'::regprocedure))::text,'UTF8')),'hex') AS plan_pin \gset
SELECT 'ADMIN_SESSION_PLAN_SHA256='||:'plan_pin';
\if :review_mode
SELECT 'ADMIN_SESSION_REVIEW_OK_NO_DDL';
ROLLBACK;
\else
SELECT :'plan_pin'=current_setting('wokker_admin.approved') AND current_setting('wokker_admin.receipt')~'^[0-9a-f]{64}$'
 AND current_setting('wokker_admin.receipt')<>repeat('0',64) AS plan_approved \gset
\if :plan_approved
\else
DO $$ BEGIN RAISE EXCEPTION 'ADMIN_SESSION_HOLD_APPROVAL'; END $$;
\endif
CREATE ROLE wokker_native_admin_session NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
GRANT USAGE ON SCHEMA central_employee TO wokker_native_admin_session;
GRANT EXECUTE ON FUNCTION central_employee.resolve_session(text) TO wokker_native_admin_session;
DO $check$
DECLARE r text:='wokker_native_admin_session';
BEGIN
 IF EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND c.relkind IN ('r','p','v','m','f')
 AND CASE WHEN c.relkind IN ('r','p','v','m','f') THEN (has_table_privilege(r,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(r,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')) ELSE false END)
 OR EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(r,c.oid,'USAGE,SELECT,UPDATE') ELSE false END)
 OR EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
 WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_' AND f.prosecdef
 AND has_schema_privilege(r,n.oid,'USAGE') AND has_function_privilege(r,f.oid,'EXECUTE')
 AND f.oid<>'central_employee.resolve_session(text)'::regprocedure)
 OR NOT has_function_privilege(r,'central_employee.resolve_session(text)','EXECUTE')
 OR has_function_privilege(r,'central_employee.logout_session(text)','EXECUTE')
 THEN RAISE EXCEPTION 'ADMIN_SESSION_HOLD_ACL'; END IF;
END $check$;
COMMIT;
SELECT 'ADMIN_SESSION_STAGE_OFF_ONE_NOLOGIN_RESOLVE_ONLY';
\endif
