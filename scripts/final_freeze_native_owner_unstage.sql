-- OFF-only rollback review/apply for exact staged native owner objects.
-- No CASCADE, login, HBA, old routine or data changes.
\set ON_ERROR_STOP on
\set VERBOSITY terse
\if :{?mode}
\else
\set mode review
\endif
\if :{?approved_rollback_plan_pin}
\else
\set approved_rollback_plan_pin ''
\endif
\if :{?rollback_receipt_pin}
\else
\set rollback_receipt_pin ''
\endif
SELECT :'mode'='rollback' AS rollback_mode, :'mode'='review' AS review_mode
\gset
\if :rollback_mode
BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE;
\elif :review_mode
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\else
DO $badmode$ BEGIN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_MODE'; END $badmode$;
\endif
SELECT set_config('wokker_auth_preflight.mode',:'mode',true) AS zzmode
\gset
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
 OR current_setting('transaction_read_only')<>(CASE WHEN current_setting('wokker_auth_preflight.mode')='rollback' THEN 'off' ELSE 'on' END)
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
\if :rollback_mode
SELECT pg_advisory_xact_lock(20471919,1006);
LOCK TABLE public.users,public.web_sessions IN SHARE ROW EXCLUSIVE MODE;
\endif
SELECT set_config('wokker_auth_preflight.plan_pin',:'applied_plan_pin',true) AS zzplan,
       set_config('wokker_auth_preflight.manifest_pin',:'applied_manifest_pin',true) AS zzmanifest,
       set_config('wokker_auth_preflight.base_metadata_pin',:'pre_base_metadata_pin',true) AS zzbase,
       set_config('wokker_auth_preflight.acl_pin',:'post_acl',true) AS zzacl,
       set_config('wokker_auth_preflight.role_pin',:'role_pin',true) AS zzrole,
       set_config('wokker_auth_preflight.membership_pin',:'membership_pin',true) AS zzmember,
       set_config('wokker_auth_preflight.trigger_pin',:'users_trigger_pin',true) AS zztrigger,
       set_config('wokker_auth_preflight.routine_pin',:'public_routine_pin',true) AS zzroutine,
       set_config('wokker_auth_preflight.approved_rollback_plan',:'approved_rollback_plan_pin',true) AS zzapproved,
       set_config('wokker_auth_preflight.rollback_receipt',:'rollback_receipt_pin',true) AS zzreceipt
\gset
DO $pre$
BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)
 OR pg_get_userbyid((SELECT datdba FROM pg_database WHERE datname=current_database()))<>current_user
 OR EXISTS(SELECT 1 FROM unnest(ARRAY['plan_pin','manifest_pin','base_metadata_pin','acl_pin','role_pin','membership_pin','trigger_pin','routine_pin']) k
 WHERE current_setting('wokker_auth_preflight.'||k) !~ '^[0-9a-f]{64}$')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_INPUT'; END IF;
 IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session')
 AND NOT (rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolcanlogin OR rolreplication OR rolbypassrls) AND rolconnlimit=0)<>4
 OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.roleid IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'))
 OR m.member IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session')))
 OR EXISTS(SELECT 1 FROM pg_stat_activity WHERE usename IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'))
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_ROLE_STATE'; END IF;
 IF (SELECT count(*) FROM pg_namespace WHERE nspname='central_pilot' AND pg_get_userbyid(nspowner)='wokker_native_pilot_session_owner')<>1
 OR (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='central_pilot')<>7
 OR (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='central_pilot')<>1
 OR (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.users'::regclass AND tgname='central_pilot_owner_revoke' AND NOT tgisinternal)<>1
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_OBJECT_SET'; END IF;
 IF EXISTS(SELECT 1 FROM central_pilot.web_sessions)
 OR (SELECT count(*) FROM central_pilot.owner_binding WHERE plan_pin=current_setting('wokker_auth_preflight.plan_pin'))<>1
 OR (SELECT count(*) FROM central_pilot.owner_binding)<>1
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_BINDING_OR_SESSION'; END IF;
END $pre$;
WITH pilot_roles AS (
 SELECT oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls,rolconnlimit
 FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session')
), pilot_ns AS (SELECT oid,nspowner,nspacl FROM pg_namespace WHERE nspname='central_pilot'),
 objects AS (SELECT c.* FROM pg_class c JOIN pilot_ns n ON n.oid=c.relnamespace),
 items AS (
 SELECT jsonb_build_array('role',oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls,rolconnlimit) j FROM pilot_roles
 UNION ALL SELECT jsonb_build_array('schema',nspowner,nspacl::text) FROM pilot_ns
 UNION ALL SELECT jsonb_build_array('relation',oid,relname,relkind::text,relowner,relacl::text,reloptions,relrowsecurity,relforcerowsecurity) FROM objects
 UNION ALL SELECT jsonb_build_array('attribute',c.relname,a.attname,a.attnum,format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attacl::text,a.attidentity::text,a.attgenerated::text)
 FROM pg_attribute a JOIN objects c ON c.oid=a.attrelid WHERE a.attnum>0 AND NOT a.attisdropped
 UNION ALL SELECT jsonb_build_array('view',c.relname,pg_get_viewdef(c.oid,false)) FROM objects c WHERE relkind='v'
 UNION ALL SELECT jsonb_build_array('index',c.relname,pg_get_indexdef(c.oid)) FROM objects c WHERE relkind='i'
 UNION ALL SELECT jsonb_build_array('constraint',c.relname,k.conname,pg_get_constraintdef(k.oid,false),k.convalidated)
 FROM pg_constraint k JOIN objects c ON c.oid=k.conrelid
 UNION ALL SELECT jsonb_build_array('routine',p.oid,p.proname,p.proowner,p.proacl::text,pg_get_functiondef(p.oid))
 FROM pg_proc p JOIN pilot_ns n ON n.oid=p.pronamespace
 UNION ALL SELECT jsonb_build_array('pilot_trigger',t.oid,t.tgenabled::text,pg_get_triggerdef(t.oid,false))
 FROM pg_trigger t WHERE t.tgrelid='public.users'::regclass AND t.tgname='central_pilot_owner_revoke' AND NOT t.tgisinternal
 UNION ALL SELECT jsonb_build_array('binding',user_id,plan_pin) FROM central_pilot.owner_binding
 UNION ALL SELECT jsonb_build_array('role_setting',setdatabase,setrole,setconfig)
 FROM pg_db_role_setting WHERE setrole IN (SELECT oid FROM pilot_roles)
)
SELECT encode(sha256(convert_to(coalesce(string_agg(j::text,E'\n' ORDER BY j::text COLLATE "C"),''),'UTF8')),'hex') AS actual_manifest FROM items
\gset
SELECT set_config('wokker_auth_preflight.actual_manifest',:'actual_manifest',true) AS zzactual
\gset
DO $manifest$
BEGIN
 IF current_setting('wokker_auth_preflight.actual_manifest') IS DISTINCT FROM current_setting('wokker_auth_preflight.manifest_pin')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_MANIFEST'; END IF;
END $manifest$;
DO $old_before$
DECLARE a_pin text; r_pin text; m_pin text; t_pin text; db_pin text; f_pin text; f_count integer; t_count integer;
BEGIN
 WITH a AS (
 SELECT 'schema' typ,n.nspname obj,x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) x WHERE n.nspname='public'
 UNION ALL SELECT 'relation',c.relname,x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x
 WHERE n.nspname='public' AND c.relname IN ('users','web_sessions')
 UNION ALL SELECT 'column',c.relname||'.'||k.attname,x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute k ON k.attrelid=c.oid
 CROSS JOIN LATERAL aclexplode(k.attacl) x
 WHERE n.nspname='public' AND c.relname IN ('users','web_sessions') AND k.attnum>0 AND NOT k.attisdropped
 )
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(typ,obj,grantor,grantee,privilege_type,is_grantable)
 ORDER BY typ COLLATE "C",obj COLLATE "C",grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') INTO a_pin FROM a WHERE grantee NOT IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'));
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO r_pin FROM pg_roles WHERE rolname NOT IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session');
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex') INTO m_pin FROM pg_auth_members;
 WITH t AS (SELECT tgname,tgenabled,tgtype,
 encode(sha256(convert_to(pg_get_triggerdef(oid,false),'UTF8')),'hex') tr_hash,
 encode(sha256(convert_to(pg_get_functiondef(tgfoid),'UTF8')),'hex') fn_hash
 FROM pg_trigger WHERE tgrelid='public.users'::regclass AND NOT tgisinternal AND tgname<>'central_pilot_owner_revoke')
 SELECT count(*),encode(sha256(convert_to(coalesce(string_agg(tr_hash||'|'||fn_hash||'|'||tgenabled::text||'|'||tgtype::text,E'\n'
 ORDER BY tgname COLLATE "C"),''),'UTF8')),'hex') INTO t_count,t_pin FROM t;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex') INTO db_pin
 FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.datname=current_database();
 WITH funcs AS (SELECT p.* FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname IN ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan','wokker_vendor_reviews',
 'wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE a.grantee=0 AND a.privilege_type='USAGE')
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE'))
 SELECT count(*),encode(sha256(convert_to(coalesce(string_agg(proname||'|'||CASE WHEN prokind IN ('f','p') THEN
 encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex') ELSE 'UNSUPPORTED_KIND' END,E'\n' ORDER BY proname COLLATE "C"),''),'UTF8')),'hex')
 INTO f_count,f_pin FROM funcs;
 IF a_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.base_metadata_pin')
 OR r_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.role_pin')
 OR m_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.membership_pin')
 OR t_count<>3 OR t_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.trigger_pin')
 OR f_count<>16 OR f_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.routine_pin')
 OR db_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.acl_pin')
 OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.web_sessions'::regclass AND NOT tgisinternal)
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_OLD_CATALOG'; END IF;
END $old_before$;
SELECT encode(sha256(convert_to(jsonb_build_array('wokker-native-owner-rollback-v1',
 current_setting('wokker_auth_preflight.sys'),current_setting('wokker_auth_preflight.oid'),current_setting('wokker_auth_preflight.dir'),
 current_setting('wokker_auth_preflight.plan_pin'),current_setting('wokker_auth_preflight.manifest_pin'),
 current_setting('wokker_auth_preflight.base_metadata_pin'),current_setting('wokker_auth_preflight.acl_pin'),
 current_setting('wokker_auth_preflight.role_pin'),current_setting('wokker_auth_preflight.membership_pin'),
 current_setting('wokker_auth_preflight.trigger_pin'),current_setting('wokker_auth_preflight.routine_pin'))::text,'UTF8')),'hex') AS rollback_plan
\gset
SELECT set_config('wokker_auth_preflight.rollback_plan',:'rollback_plan',true) AS zzrollback
\gset
\if :review_mode
SELECT 'NATIVE_OWNER_ROLLBACK_REVIEW_OK NO_DDL EXACT_OFF_STAGE';
SELECT 'ROLLBACK_PLAN_SHA256|'||current_setting('wokker_auth_preflight.rollback_plan');
ROLLBACK;
\else
DO $approval$
BEGIN
 IF current_setting('wokker_auth_preflight.approved_rollback_plan') IS DISTINCT FROM current_setting('wokker_auth_preflight.rollback_plan')
 OR current_setting('wokker_auth_preflight.rollback_receipt') !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_APPROVAL'; END IF;
END $approval$;
DROP TRIGGER central_pilot_owner_revoke ON public.users;
DROP VIEW central_pilot.auth_owner;
DROP VIEW central_pilot.session_owner;
DROP TABLE central_pilot.web_sessions;
DROP TABLE central_pilot.owner_binding;
DROP FUNCTION central_pilot.revoke_owner_session();
DROP SCHEMA central_pilot;
REVOKE SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,password_hash),UPDATE(user_id)
 ON public.users FROM wokker_native_pilot_auth_owner;
REVOKE SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,permissions,restaurant_key,additional_restaurant_keys,office_employee)
 ON public.users FROM wokker_native_pilot_session_owner;
REVOKE USAGE ON SCHEMA public FROM wokker_native_pilot_auth_owner,wokker_native_pilot_session_owner;
DROP ROLE wokker_native_pilot_login,wokker_native_pilot_session,wokker_native_pilot_auth_owner,wokker_native_pilot_session_owner;
DO $old_after$
DECLARE a_pin text; r_pin text; m_pin text; t_pin text; db_pin text; f_pin text; f_count integer; t_count integer;
BEGIN
 WITH a AS (
 SELECT 'schema' typ,n.nspname obj,x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) x WHERE n.nspname='public'
 UNION ALL SELECT 'relation',c.relname,x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x
 WHERE n.nspname='public' AND c.relname IN ('users','web_sessions')
 UNION ALL SELECT 'column',c.relname||'.'||k.attname,x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute k ON k.attrelid=c.oid
 CROSS JOIN LATERAL aclexplode(k.attacl) x
 WHERE n.nspname='public' AND c.relname IN ('users','web_sessions') AND k.attnum>0 AND NOT k.attisdropped
 )
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(typ,obj,grantor,grantee,privilege_type,is_grantable)
 ORDER BY typ COLLATE "C",obj COLLATE "C",grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') INTO a_pin FROM a ;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO r_pin FROM pg_roles WHERE rolname NOT IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session');
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex') INTO m_pin FROM pg_auth_members;
 WITH t AS (SELECT tgname,tgenabled,tgtype,
 encode(sha256(convert_to(pg_get_triggerdef(oid,false),'UTF8')),'hex') tr_hash,
 encode(sha256(convert_to(pg_get_functiondef(tgfoid),'UTF8')),'hex') fn_hash
 FROM pg_trigger WHERE tgrelid='public.users'::regclass AND NOT tgisinternal AND tgname<>'central_pilot_owner_revoke')
 SELECT count(*),encode(sha256(convert_to(coalesce(string_agg(tr_hash||'|'||fn_hash||'|'||tgenabled::text||'|'||tgtype::text,E'\n'
 ORDER BY tgname COLLATE "C"),''),'UTF8')),'hex') INTO t_count,t_pin FROM t;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex') INTO db_pin
 FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.datname=current_database();
 WITH funcs AS (SELECT p.* FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname IN ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan','wokker_vendor_reviews',
 'wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE a.grantee=0 AND a.privilege_type='USAGE')
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE'))
 SELECT count(*),encode(sha256(convert_to(coalesce(string_agg(proname||'|'||CASE WHEN prokind IN ('f','p') THEN
 encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex') ELSE 'UNSUPPORTED_KIND' END,E'\n' ORDER BY proname COLLATE "C"),''),'UTF8')),'hex')
 INTO f_count,f_pin FROM funcs;
 IF a_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.base_metadata_pin')
 OR r_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.role_pin')
 OR m_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.membership_pin')
 OR t_count<>3 OR t_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.trigger_pin')
 OR f_count<>16 OR f_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.routine_pin')
 OR db_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.acl_pin')
 OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.web_sessions'::regclass AND NOT tgisinternal)
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_OLD_CATALOG'; END IF;
IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'))
 OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='central_pilot')
 OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.users'::regclass AND tgname='central_pilot_owner_revoke')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_ROLLBACK_HOLD_RESIDUAL'; END IF;
END $old_after$;
COMMIT;
SELECT 'NATIVE_OWNER_ROLLBACK_COMMITTED EXACT_OLD_ACL_ROLE_ROUTINE_TRIGGER_PINS NO_HBA';
\endif
