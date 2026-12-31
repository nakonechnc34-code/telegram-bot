-- FINAL FREEZE central auth PUBLIC routine inventory: technical catalog identities only.
-- No SELECT of application tables, user/session rows, verifiers or credentials.
-- Required native psql variables: target_data_dir, target_db_oid, target_system_id.
-- Catalog shape/ACL facts are not authority, authentication or deployment approval.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='15s';
SET LOCAL lock_timeout='3s';
SET LOCAL row_security=off;
SELECT set_config('wokker_auth_preflight.dir',:'target_data_dir',true) AS zzdir,
       set_config('wokker_auth_preflight.oid',:'target_db_oid',true) AS zzoid,
       set_config('wokker_auth_preflight.sys',:'target_system_id',true) AS zzsys
\gset
DO $guard$
BEGIN
 IF current_database()<>'postgres'
 OR current_setting('server_version_num')::integer<>170012
 OR current_setting('transaction_read_only')<>'on'
 OR current_setting('port')<>'55432'
 OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses')<>''
 OR current_setting('unix_socket_directories')<>'/mnt/wokker-db-secure/socket'
 OR current_setting('wokker_auth_preflight.dir') !~ '^/mnt/wokker-db-secure/[^[:space:]]+$'
 OR current_setting('data_directory')<>current_setting('wokker_auth_preflight.dir')
 OR current_setting('wokker_auth_preflight.oid') !~ '^[1-9][0-9]{0,9}$'
 OR (SELECT oid::text FROM pg_database WHERE datname=current_database())
       IS DISTINCT FROM current_setting('wokker_auth_preflight.oid')
 OR current_setting('wokker_auth_preflight.sys') !~ '^[1-9][0-9]{0,19}$'
 OR (SELECT system_identifier::text FROM pg_control_system())
       IS DISTINCT FROM current_setting('wokker_auth_preflight.sys')
 THEN RAISE EXCEPTION 'AUTH_CATALOG_HOLD_IDENTITY'; END IF;
END $guard$;
WITH ns AS MATERIALIZED (
 SELECT oid,nspname,nspowner,nspacl FROM pg_namespace WHERE nspname IN
 ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan',
  'wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector',
  'wokker_yandex_health','wokker_yandex_ratings')
), funcs AS MATERIALIZED (
 SELECT p.*,n.nspname,l.lanname FROM pg_proc p JOIN ns n ON n.oid=p.pronamespace
 JOIN pg_language l ON l.oid=p.prolang
 WHERE EXISTS(SELECT 1 FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a
 WHERE a.grantee=0 AND a.privilege_type='USAGE')
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
 WHERE a.grantee=0 AND a.privilege_type='EXECUTE')
), routine AS (
 SELECT f.nspname,f.proname,pg_get_function_identity_arguments(f.oid) args,
 f.lanname,f.prokind,f.provolatile,f.prosecdef,f.proleakproof,f.proparallel,
 (f.proconfig IS NOT NULL) AS has_config,
 format_type(f.prorettype,NULL) AS ret,
 coalesce((SELECT e.extname||':'||e.extversion FROM pg_depend d JOIN pg_extension e ON e.oid=d.refobjid
  WHERE d.classid='pg_proc'::regclass AND d.objid=f.oid AND d.refclassid='pg_extension'::regclass AND d.deptype='e'),'NONE') AS extension,
 CASE WHEN f.prokind IN ('f','p') THEN encode(sha256(convert_to(pg_get_functiondef(f.oid),'UTF8')),'hex')
 ELSE 'UNSUPPORTED_KIND' END AS def_hash
 FROM funcs f
), triggers AS (
 SELECT t.tgname,n.nspname,p.proname,pg_get_function_identity_arguments(p.oid) args,
 encode(sha256(convert_to(pg_get_triggerdef(t.oid,false),'UTF8')),'hex') tr_hash,
 encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex') fn_hash
 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace b ON b.oid=c.relnamespace
 JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE b.nspname='public' AND c.relname='users' AND NOT t.tgisinternal
)
SELECT line FROM (
SELECT jsonb_build_array('PUBLIC_EFFECTIVE_ROUTINES',count(*))::text AS line FROM routine
UNION ALL SELECT jsonb_build_array('ROUTINE',nspname,proname,args,ret,lanname,prokind::text,
 provolatile::text,prosecdef,proleakproof,proparallel::text,has_config,extension,def_hash)::text FROM routine
UNION ALL SELECT jsonb_build_array('USERS_TRIGGER',tgname,nspname,proname,args,tr_hash,fn_hash)::text FROM triggers
UNION ALL SELECT jsonb_build_array('ACTIVATION','HOLD_NO_ROUTINE_BODY_OR_DATA_READ_NO_LOGIN_NO_WRITE')::text
) q ORDER BY line COLLATE "C";
ROLLBACK;
