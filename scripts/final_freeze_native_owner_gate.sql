-- OFF-only candidate authority/metadata preflight; read-only aggregate, no password verifier read.
-- Parameters must come from independently verified exact catalog and owner/policy evidence.
\set ON_ERROR_STOP on
\set VERBOSITY terse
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
-- Inputs are opaque local pins. The canonical login is never passed in plain
-- text; hash only the independently verified exact login UTF-8 bytes locally.
-- This is NOT a password hash. Do not retain or share the input pins/logs.
SELECT set_config('wokker_auth_preflight.owner_id',:'owner_uid',true) AS zzuid,
       set_config('wokker_auth_preflight.owner_login_pin',:'owner_login_pin',true) AS zzlogin,
       set_config('wokker_auth_preflight.acl_pin',:'post_acl',true) AS zzacl,
       set_config('wokker_auth_preflight.role_pin',:'role_pin',true) AS zzrole,
       set_config('wokker_auth_preflight.membership_pin',:'membership_pin',true) AS zzmember,
       set_config('wokker_auth_preflight.trigger_pin',:'users_trigger_pin',true) AS zztrigger,
       set_config('wokker_auth_preflight.routine_pin',:'public_routine_pin',true) AS zzroutine,
       set_config('wokker_auth_preflight.policy_receipt',:'policy_receipt_pin',true) AS zzreceipt,
       set_config('wokker_auth_preflight.campaign',:'campaign',true) AS zzcampaign,
       set_config('wokker_auth_preflight.auth_pool',:'auth_pool',true) AS zzpool,
       set_config('wokker_auth_preflight.auth_direct',:'auth_direct',true) AS zzdirect,
       set_config('wokker_auth_preflight.first_login',:'first_login',true) AS zzfirst,
       set_config('wokker_auth_preflight.delegated',:'delegated_resets',true) AS zzdelegated,
       set_config('wokker_auth_preflight.challenge',:'browser_challenge',true) AS zzchallenge
\gset
DO $preflight$
DECLARE
  dbid oid; dbowner oid; a_pin text; r_pin text; m_pin text; t_pin text; f_pin text;
  required_count integer; found_count integer; routine_count integer; bad_count integer;
  schemas text[] := ARRAY['public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan',
  'wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings'];
BEGIN
 IF current_setting('wokker_auth_preflight.owner_id') !~ '^[1-9][0-9]{0,17}$'
 OR EXISTS(SELECT 1 FROM unnest(ARRAY['owner_login_pin','acl_pin','role_pin','membership_pin','trigger_pin','routine_pin','policy_receipt']) k
 WHERE current_setting('wokker_auth_preflight.'||k) !~ '^[0-9a-f]{64}$')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_INPUT'; END IF;
 -- Inputs are independently attested by operator from authoritative existing
 -- deployed configuration. This SQL cannot prove the evidence provenance.
 IF current_setting('wokker_auth_preflight.campaign') <> '0'
 OR current_setting('wokker_auth_preflight.auth_pool') <> '0'
 OR current_setting('wokker_auth_preflight.auth_direct') <> '0'
 OR EXISTS(SELECT 1 FROM unnest(ARRAY['first_login','delegated','challenge']) k
 WHERE current_setting('wokker_auth_preflight.'||k) NOT IN ('0','1'))
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_POLICY'; END IF;
 SELECT oid,datdba INTO dbid,dbowner FROM pg_database WHERE datname=current_database();
 IF pg_get_userbyid(dbowner)<>current_user THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_DB_OWNER'; END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex')
 INTO a_pin FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.oid=dbid;
 IF a_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.acl_pin')
 OR EXISTS(SELECT 1 FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
 WHERE d.oid=dbid AND a.grantee=0 AND a.privilege_type='TEMPORARY')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_TEMP_ACL'; END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO r_pin FROM pg_roles;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex') INTO m_pin FROM pg_auth_members;
 IF r_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.role_pin')
 OR m_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.membership_pin')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_ROLE_PIN'; END IF;
 IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN
 ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'))
 OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='central_pilot')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_COLLISION'; END IF;
 IF (SELECT count(*) FROM pg_namespace WHERE nspname=ANY(schemas))<>9
 OR EXISTS(SELECT 1 FROM pg_namespace WHERE left(nspname,3)<>'pg_' AND nspname<>'information_schema' AND NOT nspname=ANY(schemas))
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_SCHEMA'; END IF;
 -- Validate exact current native projection fields and primary keys; extra
 -- base fields are deliberately left in place and never selected.
 WITH wanted(tab,col,typ) AS (VALUES
 ('users','user_id','bigint'),('users','login','text'),('users','position','text'),
 ('users','is_super_admin','boolean'),('users','is_admin','boolean'),('users','is_fired','boolean'),
 ('users','is_blocked','boolean'),('users','permissions','jsonb'),('users','restaurant_key','text'),
 ('users','additional_restaurant_keys','text[]'),('users','office_employee','boolean'),('users','password_hash','text'),
 ('web_sessions','token','text'),('web_sessions','user_id','bigint'),('web_sessions','last_used_at','timestamp with time zone'))
 SELECT count(*),count(a.attnum) INTO required_count,found_count FROM wanted w
 LEFT JOIN pg_namespace n ON n.nspname='public'
 LEFT JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=w.tab AND c.relkind='r' AND NOT c.relrowsecurity AND NOT c.relforcerowsecurity
 LEFT JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname=w.col AND a.attnum>0 AND NOT a.attisdropped
 AND format_type(a.atttypid,a.atttypmod)=w.typ;
 IF required_count<>15 OR found_count<>15
 OR EXISTS(SELECT 1 FROM (VALUES ('users','user_id'),('web_sessions','token')) w(tab,col)
 WHERE NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname=w.col AND a.attnotnull
 JOIN pg_constraint k ON k.conrelid=c.oid AND k.contype='p' AND k.convalidated AND k.conkey=ARRAY[a.attnum]
 WHERE n.nspname='public' AND c.relname=w.tab))
 OR NOT EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid='public.web_sessions'::regclass AND attname='user_id' AND attnotnull AND attnum>0 AND NOT attisdropped)
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_AUTH_SHAPE'; END IF;
 IF EXISTS(SELECT 1 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a
 WHERE n.nspname=ANY(schemas) AND a.grantee=0 AND a.privilege_type='CREATE')
 OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace CROSS JOIN LATERAL
 aclexplode(coalesce(c.relacl,acldefault(CASE WHEN c.relkind='S' THEN 'S'::"char" ELSE 'r'::"char" END,c.relowner))) a
 WHERE n.nspname=ANY(schemas) AND c.relkind IN ('r','p','v','m','f','S') AND a.grantee=0)
 OR EXISTS(SELECT 1 FROM pg_attribute x JOIN pg_class c ON c.oid=x.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace
 CROSS JOIN LATERAL aclexplode(x.attacl) a WHERE n.nspname=ANY(schemas) AND x.attnum>0 AND NOT x.attisdropped AND a.grantee=0)
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_PUBLIC_ACCESS'; END IF;
 IF EXISTS(SELECT 1 FROM pg_roles r WHERE NOT r.rolsuper AND
 (r.rolcanlogin OR EXISTS(SELECT 1 FROM pg_roles l WHERE l.rolcanlogin AND NOT l.rolsuper AND pg_has_role(l.oid,r.oid,'MEMBER'))))
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_REACHABLE_ROLE_DRIFT'; END IF;
 WITH trigs AS (SELECT t.tgname,t.tgenabled,t.tgtype,
 encode(sha256(convert_to(pg_get_triggerdef(t.oid,false),'UTF8')),'hex') tr_hash,
 encode(sha256(convert_to(pg_get_functiondef(t.tgfoid),'UTF8')),'hex') fn_hash
 FROM pg_trigger t WHERE t.tgrelid='public.users'::regclass AND NOT t.tgisinternal)
 SELECT count(*),encode(sha256(convert_to(coalesce(string_agg(tr_hash||'|'||fn_hash||'|'||tgenabled::text||'|'||tgtype::text,E'\n'
 ORDER BY tgname COLLATE "C"),''),'UTF8')),'hex') INTO found_count,t_pin FROM trigs;
 IF found_count<>3 OR t_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.trigger_pin')
 OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.web_sessions'::regclass AND NOT tgisinternal)
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_TRIGGER_PIN'; END IF;
 WITH funcs AS (SELECT p.* FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname=ANY(schemas)
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE a.grantee=0 AND a.privilege_type='USAGE')
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE'))
 SELECT count(*),count(*) FILTER(WHERE prosecdef OR prokind<>'f' OR pronamespace<>'public'::regnamespace
 OR EXISTS(SELECT 1 FROM pg_depend d WHERE d.classid='pg_proc'::regclass AND d.objid=funcs.oid AND d.refclassid='pg_extension'::regclass AND d.deptype='e')),
 encode(sha256(convert_to(coalesce(string_agg(proname||'|'||CASE WHEN prokind IN ('f','p') THEN
 encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex') ELSE 'UNSUPPORTED_KIND' END,E'\n' ORDER BY proname COLLATE "C"),''),'UTF8')),'hex')
 INTO routine_count,bad_count,f_pin FROM funcs;
 IF routine_count<>16 OR bad_count<>0 OR f_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.routine_pin')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_ROUTINE_PIN'; END IF;
END $preflight$;
-- The only business-table read is aggregate (no verifier or personal row output).
-- Exact stable owner UID AND canonical login digest, account active/non-guest.
-- A case-insensitive duplicate anywhere denies even if blocked/fired.
DO $authority$
DECLARE n_match bigint; n_active bigint; n_same_login bigint;
BEGIN
 WITH target AS MATERIALIZED (
 SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked
 FROM public.users WHERE user_id=current_setting('wokker_auth_preflight.owner_id')::bigint
 ), matches AS (
 SELECT count(*) n FROM target WHERE login IS NOT NULL AND btrim(login)=login AND login<>''
 AND encode(sha256(convert_to(login,'UTF8')),'hex')=current_setting('wokker_auth_preflight.owner_login_pin')
 ), active AS (
 SELECT count(*) n FROM target WHERE login IS NOT NULL AND btrim(login)=login AND login<>''
 AND is_super_admin IS TRUE AND is_admin IS NOT NULL AND is_fired IS FALSE AND is_blocked IS FALSE
 AND position IS NOT NULL AND btrim(position)<>'' AND lower(btrim(position))<>'тайный гость'
 ), same_login AS (
 SELECT count(*) n FROM public.users u CROSS JOIN target t WHERE lower(u.login)=lower(t.login)
 )
 SELECT matches.n,active.n,same_login.n INTO n_match,n_active,n_same_login FROM matches,active,same_login;
 IF n_match<>1 OR n_active<>1 OR n_same_login<>1
 THEN RAISE EXCEPTION 'NATIVE_OWNER_GATE_HOLD_AUTHORITY'; END IF;
END $authority$;
SELECT 'NATIVE_OWNER_METADATA_AUTHORITY_REVIEW_OK NO_DDL NO_VERIFIER NO_AUTHENTICATION';
SELECT 'HOLD_OPERATOR_POLICY_PROVENANCE_WRITER_FREEZE_ROLE_HBA_AND_EXPLICIT_APPROVAL';
ROLLBACK;
