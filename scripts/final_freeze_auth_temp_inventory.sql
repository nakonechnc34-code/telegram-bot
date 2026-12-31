-- FINAL FREEZE central auth TEMP dependency inventory: catalog only.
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
WITH db AS MATERIALIZED (
 SELECT oid,datdba,datacl FROM pg_database WHERE datname=current_database()
), acl AS MATERIALIZED (
 SELECT a.grantor,a.grantee,a.privilege_type,a.is_grantable FROM db
 CROSS JOIN LATERAL aclexplode(coalesce(db.datacl,acldefault('d',db.datdba))) a
), roles AS MATERIALIZED (
 SELECT oid,rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,
 rolreplication,rolbypassrls FROM pg_roles
), reach AS MATERIALIZED (
 SELECT r.*,
 (r.rolcanlogin OR EXISTS(SELECT 1 FROM roles l WHERE l.rolcanlogin AND NOT l.rolsuper
 AND pg_has_role(l.oid,r.oid,'MEMBER'))) AS reachable,
 has_database_privilege(r.oid,(SELECT oid FROM db),'CONNECT') AS current_connect,
 has_database_privilege(r.oid,(SELECT oid FROM db),'TEMP') AS current_temp,
 (r.oid=(SELECT datdba FROM db)
 OR pg_has_role(r.oid,(SELECT datdba FROM db),'USAGE')
 OR EXISTS(SELECT 1 FROM acl a WHERE a.grantee<>0 AND a.privilege_type='TEMPORARY'
 AND (a.grantee=r.oid OR pg_has_role(r.oid,a.grantee,'USAGE')))) AS independent_temp
 FROM roles r WHERE NOT r.rolsuper
), candidates AS MATERIALIZED (
 SELECT * FROM reach WHERE reachable AND current_temp AND NOT independent_temp
), post_acl AS (
 SELECT * FROM acl WHERE NOT (grantee=0 AND privilege_type='TEMPORARY')
 UNION ALL SELECT (SELECT datdba FROM db),c.oid,'TEMPORARY',false FROM candidates c
), pins AS (
 SELECT
 (SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(grantor,grantee,privilege_type,is_grantable)
 ORDER BY grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') FROM acl) AS before_acl,
 (SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(grantor,grantee,privilege_type,is_grantable)
 ORDER BY grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') FROM post_acl) AS candidate_acl,
 (SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex') FROM roles) AS role_pin,
 (SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex') FROM pg_auth_members) AS membership_pin,
 (SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname) ORDER BY oid)::text,'[]'),'UTF8')),'hex') FROM candidates) AS candidate_pin
)
SELECT line FROM (
 SELECT jsonb_build_array('IDENTITY','PROTECTED_LOCAL_PG17_READ_ONLY_OK')::text line
 UNION ALL SELECT jsonb_build_array('DB_OWNER_IS_EXECUTOR',pg_get_userbyid(datdba)=current_user)::text FROM db
 UNION ALL SELECT jsonb_build_array('PUBLIC_TEMP_GRANTS',count(*))::text FROM acl WHERE grantee=0 AND privilege_type='TEMPORARY'
 UNION ALL SELECT jsonb_build_array('PUBLIC_TEMP_OWNER_NONGRANTABLE',(count(*)=1 AND bool_and(grantor=(SELECT datdba FROM db) AND NOT is_grantable)))::text
 FROM acl WHERE grantee=0 AND privilege_type='TEMPORARY'
 UNION ALL SELECT jsonb_build_array('REACHABLE_EXISTING_NON_SUPER_ROLES',count(*))::text FROM reach WHERE reachable
 UNION ALL SELECT jsonb_build_array('REACHABLE_EXISTING_TEMP_ONLY_PUBLIC',count(*))::text FROM candidates
 UNION ALL SELECT jsonb_build_array('UNREACHABLE_NON_SUPER_TEMP_ONLY_PUBLIC',count(*))::text FROM reach WHERE NOT reachable AND current_temp AND NOT independent_temp
 UNION ALL SELECT jsonb_build_array('REVIEW_TEMP_REPLACEMENT_ROLE',rolname,oid,rolcanlogin,current_connect)::text FROM candidates
 UNION ALL SELECT jsonb_build_array('PRE_ACL_SHA256',before_acl)::text FROM pins
 UNION ALL SELECT jsonb_build_array('CANDIDATE_POST_ACL_SHA256',candidate_acl)::text FROM pins
 UNION ALL SELECT jsonb_build_array('ROLE_CATALOG_SHA256',role_pin)::text FROM pins
 UNION ALL SELECT jsonb_build_array('MEMBERSHIP_CATALOG_SHA256',membership_pin)::text FROM pins
 UNION ALL SELECT jsonb_build_array('REPLACEMENT_SET_SHA256',candidate_pin)::text FROM pins
 UNION ALL SELECT jsonb_build_array('ACTIVATION','HOLD_REVIEW_ALL_LEGACY_REQUIREMENTS_AND_OWNER_APPROVAL_NO_DDL')::text
) q ORDER BY line COLLATE "C";
ROLLBACK;
