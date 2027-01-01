-- OFF candidate: exact self profile + business contact directory only.
-- Default is catalog-only REVIEW. Stage creates TWO NOLOGIN roles and readonly
-- security-definer functions; no HBA, LOGIN, session/user/business writes.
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
SELECT pg_advisory_xact_lock(20471919,1143);
LOCK TABLE public.users,public.restaurants IN ACCESS SHARE MODE;
\else
DO $$ BEGIN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_MODE'; END $$;
\endif
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='15s';
SET LOCAL lock_timeout='3s';
SET LOCAL row_security=off;
SELECT set_config('wokker_personal.dir',:'target_data_dir',true) AS zzdir,
 set_config('wokker_personal.oid',:'target_db_oid',true) AS zzoid,
 set_config('wokker_personal.sys',:'target_system_id',true) AS zzsys,
 set_config('wokker_personal.source',:'source_pin',true) AS zzsource,
 set_config('wokker_personal.approved',:'approved_plan_pin',true) AS zzapproved,
 set_config('wokker_personal.approval_receipt',:'approval_receipt_pin',true) AS zzreceipt \gset
DO $guard$
BEGIN
 IF current_user<>'postgres' OR current_database()<>'postgres'
 OR current_setting('server_version_num')<>'170012'
 OR current_setting('port')<>'55432' OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' OR current_setting('unix_socket_directories')<>'/mnt/wokker-db-secure/socket'
 OR current_setting('data_directory')<>'/mnt/wokker-db-secure/pgdata'
 OR current_setting('data_directory')<>current_setting('wokker_personal.dir')
 OR (SELECT oid::text FROM pg_database WHERE datname=current_database())<>current_setting('wokker_personal.oid')
 OR (SELECT system_identifier::text FROM pg_control_system())<>current_setting('wokker_personal.sys')
 OR current_setting('wokker_personal.source')!~'^[0-9a-f]{64}$'
 OR current_setting('wokker_personal.source')=repeat('0',64)
 THEN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_IDENTITY'; END IF;
 IF to_regnamespace('wokker_mobile_personal') IS NOT NULL OR EXISTS(
   SELECT FROM pg_roles WHERE rolname IN ('wokker_mobile_personal_owner','wokker_mobile_personal_reader'))
 THEN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_PREEXISTING'; END IF;
 IF to_regprocedure('central_employee.resolve_session(text)') IS NULL OR NOT EXISTS(
   SELECT FROM pg_proc f JOIN pg_roles r ON r.oid=f.proowner
   WHERE f.oid=to_regprocedure('central_employee.resolve_session(text)') AND f.prosecdef
   AND r.rolname='wokker_native_employee_session_owner')
 THEN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_EXISTING_AUTH'; END IF;
 IF EXISTS(SELECT FROM pg_class WHERE oid IN ('public.users'::regclass,'public.restaurants'::regclass,'central_employee.web_sessions'::regclass)
  AND (relkind<>'r' OR relrowsecurity OR relforcerowsecurity))
 THEN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_RELATION_MODE'; END IF;
 IF EXISTS(
 SELECT FROM (VALUES
 ('public.users','user_id'),('public.users','login'),('public.users','full_name'),('public.users','position'),
 ('public.users','is_admin'),('public.users','is_super_admin'),('public.users','is_fired'),('public.users','is_blocked'),
 ('public.users','restaurant_key'),('public.users','additional_restaurant_keys'),('public.users','office_employee'),
 ('public.users','phone'),('public.users','birth_date'),('public.users','hire_date'),
 ('public.restaurants','key'),('public.restaurants','name'),('public.restaurants','force_status'),
 ('public.restaurants','territory_manager_id'),('public.restaurants','address'),('public.restaurants','hours'),
 ('public.restaurants','phone'),('public.restaurants','org'),('public.restaurants','sort'),
 ('central_employee.web_sessions','token'),('central_employee.web_sessions','user_id'),('central_employee.web_sessions','last_used_at')) v(rel,col)
 WHERE NOT EXISTS(SELECT FROM pg_attribute a WHERE a.attrelid=v.rel::regclass AND a.attname=v.col AND a.attnum>0 AND NOT a.attisdropped))
 THEN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_COLUMNS'; END IF;
END $guard$;
SELECT encode(sha256(convert_to(jsonb_build_object(
 'target',current_setting('wokker_personal.sys'),'oid',current_setting('wokker_personal.oid'),
 'source',current_setting('wokker_personal.source'),'auth',pg_get_functiondef('central_employee.resolve_session(text)'::regprocedure),
 'relations',(SELECT jsonb_agg(jsonb_build_array(oid,relowner,coalesce(relacl::text,''),relrowsecurity,relforcerowsecurity) ORDER BY oid) FROM pg_class WHERE oid IN ('public.users'::regclass,'public.restaurants'::regclass,'central_employee.web_sessions'::regclass)),
 'catalog',(SELECT jsonb_agg(jsonb_build_array(a.attrelid::regclass::text,a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,coalesce(a.attacl::text,'')) ORDER BY a.attrelid,a.attnum)
   FROM pg_attribute a WHERE a.attrelid IN ('public.users'::regclass,'public.restaurants'::regclass,'central_employee.web_sessions'::regclass)
    AND a.attnum>0 AND NOT a.attisdropped))::text,'UTF8')),'hex') AS plan_pin \gset
\if :review_mode
SELECT 'PERSONAL_SOURCE_PLAN_SHA256='||:'plan_pin';
SELECT 'PERSONAL_SOURCE_REVIEW_OK_NO_DDL';
ROLLBACK;
\else
SELECT :'plan_pin'=current_setting('wokker_personal.approved')
 AND current_setting('wokker_personal.approval_receipt')~'^[0-9a-f]{64}$'
 AND current_setting('wokker_personal.approval_receipt')<>repeat('0',64) AS plan_approved \gset
\if :plan_approved
\else
DO $$ BEGIN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_APPROVAL'; END $$;
\endif
CREATE ROLE wokker_mobile_personal_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_mobile_personal_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE SCHEMA wokker_mobile_personal AUTHORIZATION wokker_mobile_personal_owner;
REVOKE ALL ON SCHEMA wokker_mobile_personal FROM PUBLIC;
GRANT USAGE ON SCHEMA public,central_employee TO wokker_mobile_personal_owner;
GRANT SELECT(user_id,login,full_name,position,is_admin,is_super_admin,is_fired,is_blocked,
 restaurant_key,additional_restaurant_keys,office_employee,phone,birth_date,hire_date)
 ON public.users TO wokker_mobile_personal_owner;
GRANT SELECT(key,name,force_status,territory_manager_id,address,hours,phone,org,sort)
 ON public.restaurants TO wokker_mobile_personal_owner;
GRANT SELECT(token,user_id,last_used_at) ON central_employee.web_sessions TO wokker_mobile_personal_owner;
SET ROLE wokker_mobile_personal_owner;
CREATE FUNCTION wokker_mobile_personal.actor(p_key text)
RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT u.user_id::bigint FROM central_employee.web_sessions s JOIN public.users u ON u.user_id=s.user_id
 WHERE p_key~'^[0-9a-f]{64}$' AND s.token=p_key AND s.last_used_at>pg_catalog.now()-interval '30 days'
 AND u.login IS NOT NULL AND btrim(u.login)=u.login AND lower(u.login)~'^[a-z]{3}[0-9]{2}$'
 AND u.is_fired IS FALSE AND u.is_blocked IS FALSE AND u.is_admin IS NOT NULL AND u.is_super_admin IS NOT NULL
 AND u.position IS NOT NULL AND btrim(u.position)<>'' AND lower(btrim(u.position))<>'тайный гость'
 AND (SELECT count(*) FROM public.users x WHERE lower(x.login)=lower(u.login))=1
$$;
CREATE FUNCTION wokker_mobile_personal.active_point(p_key text,p_name text,p_status text)
RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
 SELECT p_key IS NOT NULL AND p_name IS NOT NULL
 AND lower(btrim(COALESCE(p_status,'open'))) NOT IN ('closed','temporary_closed','temporarily_closed')
 AND lower(btrim(p_key))<>'office' AND translate(btrim(p_name),'ОФИС','офис')<>'офис'
$$;
CREATE FUNCTION wokker_mobile_personal.profile(p_key text)
RETURNS TABLE(actor_user_id bigint,full_name text,"position" text,phone text,birth_date text,hire_date text,restaurant text,work_restaurants text[])
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT u.user_id::bigint,u.full_name::text,u.position::text,u.phone::text,u.birth_date::text,u.hire_date::text,
 p.name::text,
 CASE WHEN p.key IS NOT NULL AND p.territory_manager_id IS NOT NULL AND u.office_employee IS NOT TRUE
 THEN ARRAY[p.name::text] || ARRAY(SELECT r.name::text FROM public.restaurants r
 WHERE r.key=ANY(COALESCE(u.additional_restaurant_keys::text[],ARRAY[]::text[])) AND r.key<>p.key
 AND r.territory_manager_id=p.territory_manager_id
 AND wokker_mobile_personal.active_point(r.key::text,r.name::text,r.force_status::text)
 ORDER BY r.sort,r.name,r.key) ELSE NULL END
 FROM public.users u LEFT JOIN public.restaurants p ON p.key=u.restaurant_key
 AND wokker_mobile_personal.active_point(p.key::text,p.name::text,p.force_status::text)
 WHERE u.user_id=wokker_mobile_personal.actor(p_key)
$$;
CREATE FUNCTION wokker_mobile_personal.directory(p_key text)
RETURNS TABLE(actor_user_id bigint,key text,name text,address text,hours text,phone text,org text,active boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT actor.uid,r.key::text,r.name::text,r.address::text,r.hours::text,r.phone::text,r.org::text,true
 FROM (SELECT wokker_mobile_personal.actor(p_key) AS uid) actor CROSS JOIN public.restaurants r
 WHERE actor.uid IS NOT NULL AND wokker_mobile_personal.active_point(r.key::text,r.name::text,r.force_status::text)
 ORDER BY r.sort,r.name,r.key
$$;
REVOKE ALL ON FUNCTION wokker_mobile_personal.actor(text),wokker_mobile_personal.active_point(text,text,text),
 wokker_mobile_personal.profile(text),wokker_mobile_personal.directory(text) FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_mobile_personal TO wokker_mobile_personal_reader;
GRANT EXECUTE ON FUNCTION wokker_mobile_personal.profile(text),wokker_mobile_personal.directory(text) TO wokker_mobile_personal_reader;
RESET ROLE;
DO $check$
DECLARE r text:='wokker_mobile_personal_reader';
BEGIN
 IF EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_'
 AND c.relkind IN ('r','p','v','m','f') AND
 (has_table_privilege(r,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
  OR has_any_column_privilege(r,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
 OR EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
 WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_'
 AND f.prosecdef AND has_schema_privilege(r,n.oid,'USAGE') AND has_function_privilege(r,f.oid,'EXECUTE')
 AND f.oid NOT IN ('wokker_mobile_personal.profile(text)'::regprocedure,'wokker_mobile_personal.directory(text)'::regprocedure))
 OR has_function_privilege(r,'wokker_mobile_personal.actor(text)','EXECUTE')
 OR has_function_privilege(r,'wokker_mobile_personal.active_point(text,text,text)','EXECUTE')
 OR NOT has_function_privilege(r,'wokker_mobile_personal.profile(text)','EXECUTE')
 OR NOT has_function_privilege(r,'wokker_mobile_personal.directory(text)','EXECUTE')
 THEN RAISE EXCEPTION 'PERSONAL_SOURCE_HOLD_READER_ACL'; END IF;
END $check$;
COMMIT;
SELECT 'PERSONAL_SOURCE_STAGE_OFF_TWO_NOLOGIN_FUNCTIONS_ONLY';
\endif
