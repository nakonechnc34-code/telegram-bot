-- FINAL FREEZE central auth: catalog-only, strict protected candidate identity.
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
WITH rels AS MATERIALIZED (
 SELECT c.* FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='public' AND c.relname IN
 ('users','web_sessions','wokker_employee_first_login','wokker_employee_password_campaign',
  'wokker_employee_password_campaign_members','wokker_employee_browser_challenge')
), expected(tab,col,typ) AS (VALUES
 ('users','user_id','bigint'),('users','login','text'),('users','position','text'),
 ('users','is_super_admin','boolean'),('users','is_admin','boolean'),('users','is_fired','boolean'),
 ('users','is_blocked','boolean'),('users','permissions','jsonb'),('users','restaurant_key','text'),
 ('users','additional_restaurant_keys','text[]'),('users','office_employee','boolean'),
 ('users','password_hash','text'),
 ('web_sessions','token','text'),('web_sessions','user_id','bigint'),('web_sessions','last_used_at','timestamptz'),
 ('wokker_employee_password_campaign_members','user_id','bigint'),
 ('wokker_employee_password_campaign_members','completed_at','timestamptz')
), fields AS MATERIALIZED (
 SELECT e.*,a.attnum,a.attnotnull,a.atttypid,
 CASE WHEN a.attnum IS NULL THEN 'MISSING'
      WHEN a.atttypid=to_regtype(e.typ) THEN 'MATCH' ELSE 'TYPE_MISMATCH' END AS status
 FROM expected e LEFT JOIN rels r ON r.relname=e.tab
 LEFT JOIN pg_attribute a ON a.attrelid=r.oid AND a.attname=e.col AND a.attnum>0 AND NOT a.attisdropped
), base AS MATERIALIZED (
 SELECT r.oid,r.relname,r.relowner,r.relacl,r.relrowsecurity,r.relforcerowsecurity,r.relkind,
 p.rolcanlogin,p.rolsuper,p.rolbypassrls,p.rolcreaterole,p.rolcreatedb
 FROM rels r JOIN pg_roles p ON p.oid=r.relowner
 WHERE r.relname IN ('users','web_sessions')
), access AS MATERIALIZED (
 SELECT b.relname,
 (SELECT count(*) FROM aclexplode(coalesce(b.relacl,acldefault('r',b.relowner))) a WHERE a.grantee=0) public_table_grants,
 (SELECT count(*) FROM pg_attribute x CROSS JOIN LATERAL aclexplode(x.attacl) a
   WHERE x.attrelid=b.oid AND x.attnum>0 AND NOT x.attisdropped AND a.grantee=0) public_column_grants,
 (SELECT count(*) FROM pg_roles p WHERE p.rolcanlogin AND NOT p.rolsuper AND p.oid<>b.relowner
   AND has_table_privilege(p.oid,b.oid,'SELECT')) other_login_table_select,
 (SELECT count(*) FROM pg_roles p WHERE p.rolcanlogin AND NOT p.rolsuper AND p.oid<>b.relowner
   AND has_any_column_privilege(p.oid,b.oid,'SELECT')) other_login_column_select,
 (SELECT count(*) FROM pg_roles p JOIN pg_attribute a ON a.attrelid=b.oid AND a.attname='password_hash'
   WHERE b.relname='users' AND a.attnum>0 AND NOT a.attisdropped AND p.rolcanlogin
   AND NOT p.rolsuper AND p.oid<>b.relowner AND has_column_privilege(p.oid,b.oid,a.attnum,'SELECT'))
   other_login_verifier_select,
 (SELECT count(*) FROM pg_auth_members m WHERE m.roleid=b.relowner) owner_memberships,
 (SELECT count(*) FROM pg_policy p WHERE p.polrelid=b.oid) policy_count,
 (SELECT count(*) FROM pg_policy p WHERE p.polrelid=b.oid AND 0::oid=ANY(p.polroles)) public_policy_count,
 (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid=b.oid AND NOT t.tgisinternal) user_trigger_count
 FROM base b
), identities AS MATERIALIZED (
 SELECT b.relname,
 (SELECT count(*) FROM pg_constraint k JOIN pg_attribute a ON a.attrelid=b.oid
  AND a.attname=CASE WHEN b.relname='users' THEN 'user_id' ELSE 'token' END
  WHERE k.conrelid=b.oid AND k.contype='p' AND k.convalidated AND k.conkey=ARRAY[a.attnum]) exact_pk,
 (SELECT count(*) FROM pg_index i JOIN pg_attribute a ON a.attrelid=b.oid
  AND a.attname='login' WHERE b.relname='users' AND i.indrelid=b.oid AND i.indisunique
  AND i.indisvalid AND i.indisready AND i.indpred IS NULL AND i.indnkeyatts=1
  AND i.indkey[0]=a.attnum) login_plain_unique,
 (SELECT count(*) FROM pg_index i WHERE b.relname='users' AND i.indrelid=b.oid
  AND i.indisunique AND i.indisvalid AND i.indisready AND i.indexprs IS NOT NULL) expression_unique_count
 FROM base b
), flags AS (
 SELECT (SELECT count(*) FROM base WHERE relkind='r')=2
 AND NOT EXISTS(SELECT 1 FROM fields WHERE tab IN ('users','web_sessions') AND status<>'MATCH')
 AND (SELECT count(*) FROM identities WHERE exact_pk=1)=2
 AND (SELECT count(*) FROM fields WHERE (tab,col) IN (('users','user_id'),('users','login'),('web_sessions','token'))
      AND attnotnull IS TRUE)=3
 AND NOT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='central_pilot')
 AND NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('wokker_central_view_owner','wokker_central_runtime'))
 AS shape_ok
)
SELECT label||'|'||value FROM (
 SELECT 'IDENTITY' label,'PROTECTED_LOCAL_PG17_READ_ONLY_OK' value
 UNION ALL SELECT 'CATALOG_CONTRACT',CASE WHEN shape_ok THEN 'SHAPE_OK_NOT_AUTH_READY' ELSE 'HOLD_SHAPE_OR_COLLISION' END FROM flags
 UNION ALL SELECT 'FIELD_'||tab||'.'||col,status FROM fields
 UNION ALL SELECT 'TABLE_'||b.relname||'_ORDINARY', (b.relkind='r')::int::text FROM base b
 UNION ALL SELECT 'TABLE_'||b.relname||'_EXTRA_COLUMNS',count(a.attnum)::text
 FROM base b LEFT JOIN pg_attribute a ON a.attrelid=b.oid AND a.attnum>0 AND NOT a.attisdropped
 AND NOT EXISTS(SELECT 1 FROM expected e WHERE e.tab=b.relname AND e.col=a.attname) GROUP BY b.relname
 UNION ALL SELECT 'TABLE_'||b.relname||'_OWNER_LOGIN',b.rolcanlogin::int::text FROM base b
 UNION ALL SELECT 'TABLE_'||b.relname||'_OWNER_ELEVATED',(b.rolsuper OR b.rolbypassrls OR b.rolcreaterole OR b.rolcreatedb)::int::text FROM base b
 UNION ALL SELECT 'TABLE_'||b.relname||'_RLS',b.relrowsecurity::int::text FROM base b
 UNION ALL SELECT 'TABLE_'||b.relname||'_FORCE_RLS',b.relforcerowsecurity::int::text FROM base b
 UNION ALL SELECT 'TABLE_'||a.relname||'_PUBLIC_TABLE_GRANTS',a.public_table_grants::text FROM access a
 UNION ALL SELECT 'TABLE_'||a.relname||'_PUBLIC_COLUMN_GRANTS',a.public_column_grants::text FROM access a
 UNION ALL SELECT 'TABLE_'||a.relname||'_OTHER_LOGIN_TABLE_SELECT',a.other_login_table_select::text FROM access a
 UNION ALL SELECT 'TABLE_'||a.relname||'_OTHER_LOGIN_COLUMN_SELECT',a.other_login_column_select::text FROM access a
 UNION ALL SELECT 'USERS_OTHER_LOGIN_VERIFIER_SELECT',a.other_login_verifier_select::text FROM access a WHERE a.relname='users'
 UNION ALL SELECT 'TABLE_'||a.relname||'_OWNER_MEMBERSHIPS',a.owner_memberships::text FROM access a
 UNION ALL SELECT 'TABLE_'||a.relname||'_POLICIES',a.policy_count::text FROM access a
 UNION ALL SELECT 'TABLE_'||a.relname||'_PUBLIC_POLICIES',a.public_policy_count::text FROM access a
 UNION ALL SELECT 'TABLE_'||a.relname||'_USER_TRIGGERS',a.user_trigger_count::text FROM access a
 UNION ALL SELECT 'TABLE_'||i.relname||'_EXACT_PRIMARY_KEY',i.exact_pk::text FROM identities i
 UNION ALL SELECT 'USERS_LOGIN_PLAIN_UNIQUE',i.login_plain_unique::text FROM identities i WHERE i.relname='users'
 UNION ALL SELECT 'USERS_EXPRESSION_UNIQUE_INDEXES',i.expression_unique_count::text FROM identities i WHERE i.relname='users'
 UNION ALL SELECT 'CAMPAIGN_CATALOG_TABLES',count(*)::text FROM rels WHERE relname LIKE 'wokker_employee_%' AND relkind='r'
 UNION ALL SELECT 'CAMPAIGN_CATALOG_RLS_TABLES',count(*)::text FROM rels WHERE relname LIKE 'wokker_employee_%' AND relrowsecurity
 UNION ALL SELECT 'CAMPAIGN_RUNTIME_POLICY','UNVERIFIED'
 UNION ALL SELECT 'PROPOSAL_SCHEMA_COLLISIONS',count(*)::text FROM pg_namespace WHERE nspname='central_pilot'
 UNION ALL SELECT 'PROPOSAL_ROLE_COLLISIONS',count(*)::text FROM pg_roles WHERE rolname IN ('wokker_central_view_owner','wokker_central_runtime')
 UNION ALL SELECT 'PROPOSAL','OWNER_ONLY_DIRECT_VIEW_EMPTY_NEW_SESSION_STORE_OFF'
 UNION ALL SELECT 'ACTIVATION','HOLD_NO_AUTHORITY_NO_CREDENTIAL_CHECK_NO_LOGIN_NO_WRITE'
) q ORDER BY label COLLATE "C";
ROLLBACK;
