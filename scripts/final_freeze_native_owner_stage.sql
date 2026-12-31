-- OFF-only native owner stage: exact #1005 preflight, same apply transaction.
-- Review default is read-only. Explicit apply plan + independent approvals required.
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
SELECT :'mode'='apply' AS apply_mode, :'mode'='review' AS review_mode
\gset
\if :apply_mode
BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE;
\elif :review_mode
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\else
DO $badmode$ BEGIN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_HOLD_MODE'; END $badmode$;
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
 OR current_setting('transaction_read_only')<>(CASE WHEN current_setting('wokker_auth_preflight.mode')='apply' THEN 'off' ELSE 'on' END)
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
\if :apply_mode
-- External freeze of ALL role/ACL/table writers still required.
SELECT pg_advisory_xact_lock(20471919,1006);
LOCK TABLE public.users,public.web_sessions IN SHARE ROW EXCLUSIVE MODE;
\endif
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
SELECT set_config('wokker_auth_preflight.owner_receipt',:'owner_receipt_pin',true) AS zzownerreceipt,
       set_config('wokker_auth_preflight.approved_plan',:'approved_plan_pin',true) AS zzapproved,
       set_config('wokker_auth_preflight.approval_receipt',:'approval_receipt_pin',true) AS zzapproval
\gset
DO $stage_pre$
BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user)
 OR current_setting('wokker_auth_preflight.owner_receipt') !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_HOLD_OWNER_RECEIPT_OR_OPERATOR'; END IF;
END $stage_pre$;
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
 ORDER BY typ COLLATE "C",obj COLLATE "C",grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') AS base_metadata_pin FROM a
\gset
SELECT set_config('wokker_auth_preflight.base_metadata_pin',:'base_metadata_pin',true) AS zzbase
\gset
SELECT encode(sha256(convert_to(jsonb_build_array(
 'wokker-native-owner-stage-v1',
 current_setting('wokker_auth_preflight.sys'),current_setting('wokker_auth_preflight.dir'),
 current_setting('wokker_auth_preflight.oid'),current_setting('wokker_auth_preflight.owner_id'),
 current_setting('wokker_auth_preflight.owner_login_pin'),current_setting('wokker_auth_preflight.owner_receipt'),
 current_setting('wokker_auth_preflight.policy_receipt'),current_setting('wokker_auth_preflight.campaign'),
 current_setting('wokker_auth_preflight.auth_pool'),current_setting('wokker_auth_preflight.auth_direct'),
 current_setting('wokker_auth_preflight.first_login'),current_setting('wokker_auth_preflight.delegated'),
 current_setting('wokker_auth_preflight.challenge'),current_setting('wokker_auth_preflight.acl_pin'),
 current_setting('wokker_auth_preflight.role_pin'),current_setting('wokker_auth_preflight.membership_pin'),
 current_setting('wokker_auth_preflight.trigger_pin'),current_setting('wokker_auth_preflight.routine_pin'),
 current_setting('wokker_auth_preflight.base_metadata_pin'))::text,'UTF8')),'hex') AS plan_pin
\gset
SELECT set_config('wokker_auth_preflight.plan_pin',:'plan_pin',true) AS zzplan
\gset
\if :review_mode
SELECT 'NATIVE_OWNER_STAGE_REVIEW_OK NO_DDL FOUR_NOLOGIN_ROLES';
SELECT 'PRE_BASE_METADATA_SHA256|'||current_setting('wokker_auth_preflight.base_metadata_pin');
SELECT 'PLAN_SHA256|'||current_setting('wokker_auth_preflight.plan_pin');
SELECT 'HOLD_SEPARATE_EXACT_APPLY_APPROVAL_OWNER_POLICY_AND_WRITER_FREEZE';
ROLLBACK;
\else
DO $approval$
BEGIN
 IF current_setting('wokker_auth_preflight.approved_plan') IS DISTINCT FROM current_setting('wokker_auth_preflight.plan_pin')
 OR current_setting('wokker_auth_preflight.approval_receipt') !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_HOLD_APPROVAL'; END IF;
END $approval$;
-- Fixed names only. NOLOGIN plus LIMIT 0, no memberships/CONNECT/HBA changes.
CREATE ROLE wokker_native_pilot_auth_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_native_pilot_session_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_native_pilot_login NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_native_pilot_session NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
GRANT USAGE ON SCHEMA public TO wokker_native_pilot_auth_owner,wokker_native_pilot_session_owner;
GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,password_hash),UPDATE(user_id)
 ON public.users TO wokker_native_pilot_auth_owner;
GRANT SELECT(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,permissions,restaurant_key,additional_restaurant_keys,office_employee)
 ON public.users TO wokker_native_pilot_session_owner;
CREATE SCHEMA central_pilot AUTHORIZATION wokker_native_pilot_session_owner;
GRANT USAGE,CREATE ON SCHEMA central_pilot TO wokker_native_pilot_auth_owner;
SET ROLE wokker_native_pilot_session_owner;
-- Private stable principal, not the login or login digest. If its authority or
-- casefold uniqueness changes, invalidate forever until separately restaged.
CREATE TABLE central_pilot.owner_binding (
 singleton boolean PRIMARY KEY CHECK(singleton),
 user_id bigint NOT NULL UNIQUE,
 active boolean NOT NULL,
 plan_pin text NOT NULL CHECK(plan_pin ~ '^[0-9a-f]{64}$')
);
INSERT INTO central_pilot.owner_binding VALUES(true,current_setting('wokker_auth_preflight.owner_id')::bigint,true,current_setting('wokker_auth_preflight.plan_pin'));
CREATE TABLE central_pilot.web_sessions(
 token text PRIMARY KEY CHECK(token ~ '^[0-9a-f]{64}$'),
 user_id bigint NOT NULL REFERENCES central_pilot.owner_binding(user_id),
 last_used_at timestamptz NOT NULL);
CREATE VIEW central_pilot.session_owner WITH (security_barrier=true) AS
 SELECT u.user_id,u.login,u.position,u.is_super_admin,u.is_admin,u.is_fired,u.is_blocked,
 u.permissions,u.restaurant_key,u.additional_restaurant_keys,u.office_employee
 FROM public.users u WHERE EXISTS(SELECT 1 FROM central_pilot.owner_binding b WHERE b.user_id=u.user_id AND b.active)
 AND u.login IS NOT NULL AND btrim(u.login)=u.login AND u.login<>''
 AND u.is_super_admin IS TRUE AND u.is_admin IS NOT NULL AND u.is_fired IS FALSE AND u.is_blocked IS FALSE
 AND u.position IS NOT NULL AND btrim(u.position)<>'' AND lower(btrim(u.position))<>'тайный гость'
 AND NOT EXISTS(SELECT 1 FROM public.users o WHERE o.user_id<>u.user_id AND lower(o.login)=lower(u.login));
GRANT SELECT(user_id,active) ON central_pilot.owner_binding TO wokker_native_pilot_auth_owner;
GRANT USAGE ON SCHEMA central_pilot TO wokker_native_pilot_login,wokker_native_pilot_session;
GRANT SELECT(token) ON central_pilot.web_sessions TO wokker_native_pilot_login;
GRANT INSERT(token,user_id,last_used_at),DELETE ON central_pilot.web_sessions TO wokker_native_pilot_login;
GRANT SELECT ON central_pilot.session_owner,central_pilot.web_sessions TO wokker_native_pilot_session;
GRANT UPDATE(last_used_at),DELETE ON central_pilot.web_sessions TO wokker_native_pilot_session;
CREATE FUNCTION central_pilot.revoke_owner_session() RETURNS trigger
 LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $rev$
DECLARE uid bigint; owner_login text; affected boolean:=false;
BEGIN
 IF TG_TABLE_SCHEMA<>'public' OR TG_TABLE_NAME<>'users' OR TG_LEVEL<>'ROW'
 OR TG_OP NOT IN ('INSERT','UPDATE','DELETE') THEN RAISE EXCEPTION 'INVALID_PILOT_TRIGGER'; END IF;
 SELECT b.user_id INTO uid FROM central_pilot.owner_binding b WHERE b.active;
 IF uid IS NULL THEN RETURN NULL; END IF;
 SELECT lower(u.login) INTO owner_login FROM public.users u WHERE u.user_id=uid;
 IF TG_OP<>'INSERT' THEN affected:= OLD.user_id=uid OR (owner_login IS NOT NULL AND lower(OLD.login)=owner_login); END IF;
 IF TG_OP<>'DELETE' THEN affected:= affected OR NEW.user_id=uid OR (owner_login IS NOT NULL AND lower(NEW.login)=owner_login); END IF;
 IF affected IS TRUE THEN
  UPDATE central_pilot.owner_binding SET active=false WHERE user_id=uid AND active;
  DELETE FROM central_pilot.web_sessions WHERE user_id=uid;
 END IF;
 RETURN NULL;
END $rev$;
REVOKE ALL ON FUNCTION central_pilot.revoke_owner_session() FROM PUBLIC;
RESET ROLE;
SET ROLE wokker_native_pilot_auth_owner;
CREATE VIEW central_pilot.auth_owner WITH (security_barrier=true) AS
 SELECT u.user_id,u.login,u.password_hash,false AS lock_sentinel FROM public.users u
 WHERE EXISTS(SELECT 1 FROM central_pilot.owner_binding b WHERE b.user_id=u.user_id AND b.active)
 AND u.login IS NOT NULL AND btrim(u.login)=u.login AND u.login<>''
 AND u.is_super_admin IS TRUE AND u.is_admin IS NOT NULL AND u.is_fired IS FALSE AND u.is_blocked IS FALSE
 AND u.position IS NOT NULL AND btrim(u.position)<>'' AND lower(btrim(u.position))<>'тайный гость'
 AND NOT EXISTS(SELECT 1 FROM public.users o WHERE o.user_id<>u.user_id AND lower(o.login)=lower(u.login));
GRANT SELECT(user_id,login,password_hash),UPDATE(lock_sentinel) ON central_pilot.auth_owner TO wokker_native_pilot_login;
RESET ROLE;
REVOKE CREATE ON SCHEMA central_pilot FROM wokker_native_pilot_auth_owner;
CREATE TRIGGER central_pilot_owner_revoke AFTER INSERT OR UPDATE OR DELETE ON public.users
 FOR EACH ROW EXECUTE FUNCTION central_pilot.revoke_owner_session();
-- Exact postflight below; any violation rolls the entire transaction back.
DO $verify$
DECLARE r_count integer; old_role_pin text; old_member_pin text; old_trig_pin text; old_acl_pin text;
BEGIN
 SELECT count(*) INTO r_count FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session')
 AND NOT (rolsuper OR rolinherit OR rolcreaterole OR rolcreatedb OR rolcanlogin OR rolreplication OR rolbypassrls)
 AND rolconnlimit=0;
 IF r_count<>4 OR EXISTS (SELECT 1 FROM pg_auth_members m
 WHERE m.roleid IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'))
 OR m.member IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session')))
 THEN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_POST_ROLE_HOLD'; END IF;
 IF EXISTS(SELECT 1 FROM pg_roles r WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session')
 AND (has_database_privilege(r.oid,current_database(),'TEMP') OR has_database_privilege(r.oid,current_database(),'CREATE')))
 OR EXISTS(SELECT 1 FROM pg_roles r WHERE rolname IN ('wokker_native_pilot_login','wokker_native_pilot_session')
 AND (has_schema_privilege(r.oid,'central_pilot','CREATE') OR has_schema_privilege(r.oid,'public','CREATE')
 OR has_any_column_privilege(r.oid,'public.users','SELECT,INSERT,UPDATE,REFERENCES')
 OR has_table_privilege(r.oid,'public.users','DELETE,TRUNCATE,TRIGGER')
 OR has_any_column_privilege(r.oid,'public.web_sessions','SELECT,INSERT,UPDATE,REFERENCES')
 OR has_table_privilege(r.oid,'public.web_sessions','DELETE,TRUNCATE,TRIGGER')
 OR has_table_privilege(r.oid,'central_pilot.owner_binding','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')))
 OR has_any_column_privilege('wokker_native_pilot_session','central_pilot.auth_owner','SELECT')
 OR has_column_privilege('wokker_native_pilot_session_owner','public.users','password_hash','SELECT')
 OR has_function_privilege('wokker_native_pilot_login','central_pilot.revoke_owner_session()','EXECUTE')
 OR has_function_privilege('wokker_native_pilot_session','central_pilot.revoke_owner_session()','EXECUTE')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_POST_PRIVILEGE_HOLD'; END IF;
 IF (SELECT count(*) FROM central_pilot.auth_owner)<>1 OR (SELECT count(*) FROM central_pilot.session_owner)<>1
 OR (SELECT count(*) FROM central_pilot.owner_binding WHERE active)<>1 OR EXISTS(SELECT 1 FROM central_pilot.web_sessions)
 THEN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_POST_BINDING_HOLD'; END IF;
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
 ORDER BY typ COLLATE "C",obj COLLATE "C",grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') INTO old_acl_pin FROM a
 WHERE grantee NOT IN (SELECT oid FROM pg_roles WHERE rolname IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'));
 IF old_acl_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.base_metadata_pin')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_POST_OLD_ACL_HOLD'; END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO old_role_pin FROM pg_roles WHERE rolname NOT IN ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session');
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex') INTO old_member_pin FROM pg_auth_members;
 WITH t AS (SELECT tgname,tgenabled,tgtype,
 encode(sha256(convert_to(pg_get_triggerdef(oid,false),'UTF8')),'hex') tr_hash,
 encode(sha256(convert_to(pg_get_functiondef(tgfoid),'UTF8')),'hex') fn_hash
 FROM pg_trigger WHERE tgrelid='public.users'::regclass AND NOT tgisinternal AND tgname<>'central_pilot_owner_revoke')
 SELECT encode(sha256(convert_to(coalesce(string_agg(tr_hash||'|'||fn_hash||'|'||tgenabled::text||'|'||tgtype::text,E'\n'
 ORDER BY tgname COLLATE "C"),''),'UTF8')),'hex') INTO old_trig_pin FROM t;
 IF old_role_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.role_pin')
 OR old_member_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.membership_pin')
 OR old_trig_pin IS DISTINCT FROM current_setting('wokker_auth_preflight.trigger_pin')
 THEN RAISE EXCEPTION 'NATIVE_OWNER_STAGE_POST_OLD_CATALOG_HOLD'; END IF;
END $verify$;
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
SELECT encode(sha256(convert_to(coalesce(string_agg(j::text,E'\n' ORDER BY j::text COLLATE "C"),''),'UTF8')),'hex') AS manifest_pin FROM items
\gset
COMMIT;
SELECT 'NATIVE_OWNER_STAGE_APPLIED_OFF FOUR_NOLOGIN_ROLES NO_HBA NO_LOGIN';
SELECT 'APPLIED_MANIFEST_SHA256|'||:'manifest_pin';
SELECT 'PRE_BASE_METADATA_SHA256|'||:'base_metadata_pin';
SELECT 'PLAN_SHA256|'||:'plan_pin';
\endif
