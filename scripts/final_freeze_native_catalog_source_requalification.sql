-- OFF-only NEW source-derived catalog requalification, never historical proof.
-- Exact 65f2def user trigger source migrations 018/022/064 and #998 source routine aggregate.
-- No data row reads, DDL, role activation, ACL edits or generic source override.
\set ON_ERROR_STOP on
\set VERBOSITY terse
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='3s';
SELECT set_config('wokker_requal.dir',:'target_data_dir',true) AS zzdir,
       set_config('wokker_requal.oid',:'target_db_oid',true) AS zzoid,
       set_config('wokker_requal.sys',:'target_system_id',true) AS zzsys
\gset
DO $guard$
DECLARE owner_id oid; n_actual int; n_expected int; routine_count int; bad_count int; routine_pin text;
schemas text[] := ARRAY['public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan',
'wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings'];
BEGIN
 IF current_database()<>'postgres' OR current_user<>'postgres'
 OR current_setting('server_version_num')<>'170012' OR current_setting('transaction_read_only')<>'on'
 OR current_setting('port')<>'55432' OR inet_server_addr() IS NOT NULL OR inet_client_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' OR current_setting('unix_socket_directories')<>'/mnt/wokker-db-secure/socket'
 OR current_setting('wokker_requal.dir') !~ '^/mnt/wokker-db-secure/[^[:space:]]+$'
 OR current_setting('data_directory')<>current_setting('wokker_requal.dir')
 OR current_setting('wokker_requal.oid') !~ '^[1-9][0-9]{0,9}$'
 OR (SELECT oid::text FROM pg_database WHERE datname=current_database())<>current_setting('wokker_requal.oid')
 OR current_setting('wokker_requal.sys') !~ '^[1-9][0-9]{0,19}$'
 OR (SELECT system_identifier::text FROM pg_control_system())<>current_setting('wokker_requal.sys')
 THEN RAISE EXCEPTION 'REQUAL_HOLD_IDENTITY'; END IF;
 SELECT datdba INTO owner_id FROM pg_database WHERE datname=current_database();
 IF pg_get_userbyid(owner_id)<>'postgres' THEN RAISE EXCEPTION 'REQUAL_HOLD_OWNER'; END IF;
 -- Source-derived conservative replacement only: exact default DB ACL minus
 -- the previously explicitly approved PUBLIC TEMP grant, nothing else.
 WITH actual AS (
  SELECT a.grantor,a.grantee,a.privilege_type,a.is_grantable
  FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
  WHERE d.datname=current_database()
 ), expected(grantor,grantee,privilege_type,is_grantable) AS (
  VALUES (owner_id,owner_id,'CREATE',false),(owner_id,owner_id,'CONNECT',false),
         (owner_id,owner_id,'TEMPORARY',false),(owner_id,0::oid,'CONNECT',false)
 ), diff AS ((SELECT * FROM actual EXCEPT ALL SELECT * FROM expected)
         UNION ALL (SELECT * FROM expected EXCEPT ALL SELECT * FROM actual))
 SELECT count(*) INTO n_actual FROM diff;
 IF n_actual<>0 THEN RAISE EXCEPTION 'REQUAL_HOLD_POST_TEMP_ACL_NOT_MINIMAL'; END IF;
 -- Cannot silently absorb a newly reachable role or extra superuser. No role
 -- change here. Existing NOLOGIN roles are cataloged only; #1005 rechecks.
 IF (SELECT count(*) FROM pg_roles WHERE rolsuper AND rolname='postgres' AND rolcanlogin)<>1
 OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname<>'postgres' AND (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls))
 OR EXISTS(SELECT 1 FROM pg_auth_members WHERE roleid=owner_id)
 OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN
    ('wokker_native_pilot_auth_owner','wokker_native_pilot_session_owner','wokker_native_pilot_login','wokker_native_pilot_session'))
 OR EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='central_pilot')
 THEN RAISE EXCEPTION 'REQUAL_HOLD_ROLE_OR_STAGE_DRIFT'; END IF;
 IF (SELECT count(*) FROM pg_namespace WHERE nspname=ANY(schemas))<>9
 OR EXISTS(SELECT 1 FROM pg_namespace WHERE left(nspname,3)<>'pg_' AND nspname<>'information_schema' AND NOT nspname=ANY(schemas))
 THEN RAISE EXCEPTION 'REQUAL_HOLD_SCHEMA'; END IF;
 -- Exact source-based semantic trigger tuple: all three user-table triggers
 -- from old deployed source migrations, including event/ordered UPDATE cols,
 -- enable mode, function identity, no condition/arguments/deferred constraint.
 WITH actual AS (
 SELECT t.tgname::text AS name,t.tgtype::int AS typ,t.tgenabled::text AS enabled,
  f.proname::text AS fn,n.nspname::text AS fn_schema,
  ARRAY(SELECT a.attname::text FROM unnest(t.tgattr::smallint[]) WITH ORDINALITY AS col(attnum,i)
     JOIN pg_attribute a ON a.attrelid=t.tgrelid AND a.attnum=col.attnum ORDER BY col.i) AS cols,
  (t.tgqual IS NULL AND t.tgnargs=0 AND octet_length(t.tgargs)=0
     AND t.tgconstraint=0 AND t.tgconstrrelid=0 AND t.tgconstrindid=0
     AND NOT t.tgdeferrable AND NOT t.tginitdeferred AND t.tgparentid=0
     AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL AND f.prorettype='trigger'::regtype) AS clean
 FROM pg_trigger t JOIN pg_proc f ON f.oid=t.tgfoid JOIN pg_namespace n ON n.oid=f.pronamespace
 WHERE t.tgrelid='public.users'::regclass AND NOT t.tgisinternal
 ), expected(name,typ,enabled,fn,fn_schema,cols,clean) AS (
 VALUES
 ('control_guest_identity_capture',29,'O','control_remember_guest_identity','public',
      ARRAY['position','full_name','login']::text[],true),
 ('control_session_revoke_user_change',17,'O','control_revoke_sessions_on_user_change','public',
      ARRAY['password_hash','login','position','restaurant_key','is_admin','is_super_admin','is_fired','permissions']::text[],true),
 ('wokker_medbook_grant_employee_change',19,'O','wokker_medbook_grant_employee_change','public',
      ARRAY['position','is_admin','is_super_admin','is_fired','login','permissions','mobile_medbook_grant_revision']::text[],true)
 ), diff AS ((SELECT * FROM actual EXCEPT ALL SELECT * FROM expected)
         UNION ALL (SELECT * FROM expected EXCEPT ALL SELECT * FROM actual))
 SELECT count(*) INTO n_expected FROM diff;
 IF n_expected<>0 OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.web_sessions'::regclass AND NOT tgisinternal)
 THEN RAISE EXCEPTION 'REQUAL_HOLD_EXACT_USER_TRIGGER_SOURCE'; END IF;
 -- #998 exact latest source routine definitions. No unseen SECURITY DEFINER.
 WITH funcs AS (SELECT p.* FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname=ANY(schemas)
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE a.grantee=0 AND a.privilege_type='USAGE')
 AND EXISTS(SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE'))
 SELECT count(*),count(*) FILTER(WHERE prosecdef OR prokind<>'f' OR pronamespace<>'public'::regnamespace
 OR EXISTS(SELECT 1 FROM pg_depend d WHERE d.classid='pg_proc'::regclass AND d.objid=funcs.oid AND d.refclassid='pg_extension'::regclass AND d.deptype='e')),
 encode(sha256(convert_to(coalesce(string_agg(proname||'|'||CASE WHEN prokind IN ('f','p') THEN
 encode(sha256(convert_to(pg_get_functiondef(oid),'UTF8')),'hex') ELSE 'UNSUPPORTED_KIND' END,E'\n' ORDER BY proname COLLATE "C"),''),'UTF8')),'hex')
 INTO routine_count,bad_count,routine_pin FROM funcs;
 IF routine_count<>16 OR bad_count<>0 OR routine_pin<>'18af773485986b42e5a8d09ef1a3e20a50a17b9453797537850ff9a84cb3b267'
 THEN RAISE EXCEPTION 'REQUAL_HOLD_SOURCE_ROUTINE_PIN'; END IF;
END $guard$;
SELECT 'NATIVE_CATALOG_NEW_SOURCE_REQUALIFICATION_READ_ONLY_OK';
SELECT 'POST_ACL_SHA256|'||encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex')
 FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.datname=current_database();
SELECT 'ROLE_CATALOG_SHA256|'||encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex') FROM pg_roles;
SELECT 'MEMBERSHIP_CATALOG_SHA256|'||encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex') FROM pg_auth_members;
WITH trigs AS (SELECT t.tgname,t.tgenabled,t.tgtype,
 encode(sha256(convert_to(pg_get_triggerdef(t.oid,false),'UTF8')),'hex') tr_hash,
 encode(sha256(convert_to(pg_get_functiondef(t.tgfoid),'UTF8')),'hex') fn_hash
 FROM pg_trigger t WHERE t.tgrelid='public.users'::regclass AND NOT t.tgisinternal)
 SELECT 'USERS_TRIGGER_SET_SHA256|'||encode(sha256(convert_to(coalesce(string_agg(tr_hash||'|'||fn_hash||'|'||tgenabled::text||'|'||tgtype::text,E'\n'
 ORDER BY tgname COLLATE "C"),''),'UTF8')),'hex') FROM trigs;
SELECT 'PUBLIC_ROUTINES_SHA256|18af773485986b42e5a8d09ef1a3e20a50a17b9453797537850ff9a84cb3b267';
SELECT 'HOLD_OPERATOR_NEW_BASELINE_REVIEW_HISTORIC_TEMP_CONSENT_POLICY_OWNER_AND_STAGE_APPROVAL';
ROLLBACK;
