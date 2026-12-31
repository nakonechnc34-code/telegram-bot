-- FINAL FREEZE central auth detail: catalog-only, strict protected candidate identity.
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
), schema_public AS MATERIALIZED (
 SELECT n.oid,a.privilege_type FROM ns n CROSS JOIN LATERAL
 aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE a.grantee=0
), rels AS MATERIALIZED (
 SELECT c.* FROM pg_class c JOIN ns n ON n.oid=c.relnamespace
 WHERE c.relkind IN ('r','p','v','m','f','S')
), auth_rel AS MATERIALIZED (
 SELECT r.* FROM rels r JOIN ns n ON n.oid=r.relnamespace
 WHERE n.nspname='public' AND r.relname IN ('users','web_sessions')
), wanted(tab,col) AS (VALUES ('users','user_id'),('users','login'),
 ('users','is_super_admin'),('users','is_admin'),('users','is_fired'),('users','is_blocked'),
 ('web_sessions','token'),('web_sessions','user_id'),('web_sessions','last_used_at')
), attrs AS MATERIALIZED (
 SELECT w.tab,w.col,a.attnum,a.attnotnull,a.attidentity,a.attgenerated
 FROM wanted w LEFT JOIN auth_rel r ON r.relname=w.tab
 LEFT JOIN pg_attribute a ON a.attrelid=r.oid AND a.attname=w.col AND a.attnum>0 AND NOT a.attisdropped
), public_rel AS MATERIALIZED (
 SELECT r.oid,r.relnamespace,r.relkind,a.privilege_type FROM rels r CROSS JOIN LATERAL
 aclexplode(coalesce(r.relacl,acldefault(CASE WHEN r.relkind='S' THEN 'S'::"char" ELSE 'r'::"char" END,r.relowner))) a
 WHERE a.grantee=0
), public_col AS MATERIALIZED (
 SELECT r.oid,r.relnamespace,x.attnum,a.privilege_type FROM rels r
 JOIN pg_attribute x ON x.attrelid=r.oid AND x.attnum>0 AND NOT x.attisdropped
 CROSS JOIN LATERAL aclexplode(x.attacl) a WHERE a.grantee=0
), public_fn AS MATERIALIZED (
 SELECT p.oid,p.pronamespace,p.prosecdef,a.privilege_type FROM pg_proc p JOIN ns n ON n.oid=p.pronamespace
 CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0
), public_db AS MATERIALIZED (
 SELECT a.privilege_type FROM pg_database d CROSS JOIN LATERAL
 aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
 WHERE d.datname=current_database() AND a.grantee=0
), trigs AS MATERIALIZED (
 SELECT t.tgname,t.tgenabled,t.tgtype,
 encode(sha256(convert_to(pg_get_triggerdef(t.oid,false),'UTF8')),'hex') AS tr_hash,
 encode(sha256(convert_to(pg_get_functiondef(t.tgfoid),'UTF8')),'hex') AS fn_hash
 FROM pg_trigger t JOIN auth_rel r ON r.oid=t.tgrelid
 WHERE r.relname='users' AND NOT t.tgisinternal
), idx AS MATERIALIZED (
 SELECT i.indexrelid,i.indisunique,i.indisvalid,i.indisready,i.indislive,i.indimmediate,
 i.indnkeyatts,i.indnatts,i.indpred,i.indkey,i.indcollation,i.indclass,
 a.attcollation,am.amname,op.opcname,op.opcintype,
 pg_get_expr(i.indexprs,i.indrelid,false) AS expr,
 encode(sha256(convert_to(pg_get_expr(i.indexprs,i.indrelid,false),'UTF8')),'hex') AS expr_hash,
 encode(sha256(convert_to(pg_get_indexdef(i.indexrelid),'UTF8')),'hex') AS def_hash
 FROM pg_index i JOIN auth_rel r ON r.oid=i.indrelid AND r.relname='users'
 JOIN pg_attribute a ON a.attrelid=r.oid AND a.attname='login' AND a.attnum>0 AND NOT a.attisdropped
 JOIN pg_class ix ON ix.oid=i.indexrelid JOIN pg_am am ON am.oid=ix.relam
 LEFT JOIN pg_opclass op ON op.oid=i.indclass[0]
 WHERE i.indisunique AND i.indexprs IS NOT NULL
), casefold AS (
 SELECT count(*) n FROM idx WHERE indisvalid AND indisready AND indislive AND indimmediate
 AND indnkeyatts=1 AND indnatts=1 AND indpred IS NULL AND indkey[0]=0
 AND amname='btree' AND opcname='text_ops' AND opcintype='text'::regtype
 AND indcollation[0]=attcollation
 AND expr IN ('lower(login)','lower((login)::text)')
), summary AS (
 SELECT
 (SELECT count(*) FROM ns) AS schemas,
 (SELECT count(*) FROM auth_rel WHERE relkind='r') AS auth_tables,
 (SELECT count(*) FROM schema_public WHERE privilege_type='USAGE') AS pub_schema_usage,
 (SELECT count(*) FROM schema_public WHERE privilege_type='CREATE') AS pub_schema_create,
 (SELECT count(*) FROM public_rel) AS pub_rel_grants,
 (SELECT count(*) FROM public_col) AS pub_col_grants,
 (SELECT count(DISTINCT p.oid) FROM public_rel p WHERE p.relkind<>'S' AND p.privilege_type='SELECT'
    AND EXISTS(SELECT 1 FROM schema_public s WHERE s.oid=p.relnamespace AND s.privilege_type='USAGE'))
 AS effective_public_relation_read,
 (SELECT count(DISTINCT p.oid) FROM public_col p WHERE p.privilege_type='SELECT'
    AND EXISTS(SELECT 1 FROM schema_public s WHERE s.oid=p.relnamespace AND s.privilege_type='USAGE'))
 AS effective_public_column_read,
 (SELECT count(DISTINCT p.oid) FROM public_rel p WHERE p.relkind<>'S' AND p.privilege_type IN ('INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER','MAINTAIN')
    AND EXISTS(SELECT 1 FROM schema_public s WHERE s.oid=p.relnamespace AND s.privilege_type='USAGE'))
 AS effective_public_relation_write,
 (SELECT count(DISTINCT p.oid) FROM public_col p WHERE p.privilege_type IN ('INSERT','UPDATE','REFERENCES')
    AND EXISTS(SELECT 1 FROM schema_public s WHERE s.oid=p.relnamespace AND s.privilege_type='USAGE'))
 AS effective_public_column_write,
 (SELECT count(DISTINCT p.oid) FROM public_rel p WHERE p.relkind='S'
    AND EXISTS(SELECT 1 FROM schema_public s WHERE s.oid=p.relnamespace AND s.privilege_type='USAGE'))
 AS effective_public_sequence_access,
 (SELECT count(DISTINCT p.oid) FROM public_fn p WHERE p.privilege_type='EXECUTE'
    AND EXISTS(SELECT 1 FROM schema_public s WHERE s.oid=p.pronamespace AND s.privilege_type='USAGE'))
 AS effective_public_function_execute,
 (SELECT count(DISTINCT p.oid) FROM public_fn p WHERE p.prosecdef AND p.privilege_type='EXECUTE'
    AND EXISTS(SELECT 1 FROM schema_public s WHERE s.oid=p.pronamespace AND s.privilege_type='USAGE'))
 AS effective_public_security_definer_execute,
 (SELECT count(*) FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) a
    WHERE a.grantee=0 AND (d.defaclnamespace=0 OR EXISTS(SELECT 1 FROM ns WHERE oid=d.defaclnamespace)))
 AS public_default_acl_grants
)
SELECT label||'|'||value FROM (
 SELECT 'IDENTITY' label,'PROTECTED_LOCAL_PG17_READ_ONLY_OK' value
 UNION ALL SELECT 'AUTH_TABLE_COUNT',auth_tables::text FROM summary
 UNION ALL SELECT 'APPLICATION_SCHEMA_COUNT',schemas::text FROM summary
 UNION ALL SELECT 'APPLICATION_SCHEMA_OTHER_NON_SYSTEM_COUNT',count(*)::text FROM pg_namespace
  WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema' AND NOT EXISTS(SELECT 1 FROM ns WHERE ns.oid=pg_namespace.oid)
 UNION ALL SELECT 'NULLABILITY_'||tab||'.'||col,CASE WHEN attnum IS NULL THEN 'MISSING' WHEN attnotnull THEN 'NOT_NULL' ELSE 'NULLABLE' END FROM attrs
 UNION ALL SELECT 'IDENTITY_'||tab||'.'||col,CASE WHEN attnum IS NULL THEN 'MISSING' WHEN attidentity='a' THEN 'ALWAYS' WHEN attidentity='d' THEN 'BY_DEFAULT' ELSE 'NONE' END FROM attrs
 UNION ALL SELECT 'GENERATED_'||tab||'.'||col,CASE WHEN attnum IS NULL THEN 'MISSING' WHEN attgenerated='' THEN 'NONE' ELSE 'GENERATED' END FROM attrs
 UNION ALL SELECT 'PUBLIC_SCHEMA_USAGE',pub_schema_usage::text FROM summary
 UNION ALL SELECT 'PUBLIC_SCHEMA_CREATE',pub_schema_create::text FROM summary
 UNION ALL SELECT 'PUBLIC_RELATION_RAW_GRANTS',pub_rel_grants::text FROM summary
 UNION ALL SELECT 'PUBLIC_COLUMN_RAW_GRANTS',pub_col_grants::text FROM summary
 UNION ALL SELECT 'PUBLIC_EFFECTIVE_RELATION_READ',effective_public_relation_read::text FROM summary
 UNION ALL SELECT 'PUBLIC_EFFECTIVE_COLUMN_READ',effective_public_column_read::text FROM summary
 UNION ALL SELECT 'PUBLIC_EFFECTIVE_RELATION_WRITE',effective_public_relation_write::text FROM summary
 UNION ALL SELECT 'PUBLIC_EFFECTIVE_COLUMN_WRITE',effective_public_column_write::text FROM summary
 UNION ALL SELECT 'PUBLIC_EFFECTIVE_SEQUENCE_ACCESS',effective_public_sequence_access::text FROM summary
 UNION ALL SELECT 'PUBLIC_EFFECTIVE_FUNCTION_EXECUTE',effective_public_function_execute::text FROM summary
 UNION ALL SELECT 'PUBLIC_EFFECTIVE_SECURITY_DEFINER_EXECUTE',effective_public_security_definer_execute::text FROM summary
 UNION ALL SELECT 'PUBLIC_DEFAULT_ACL_GRANTS',public_default_acl_grants::text FROM summary
 UNION ALL SELECT 'PUBLIC_DATABASE_CONNECT',count(*)::text FROM public_db WHERE privilege_type='CONNECT'
 UNION ALL SELECT 'PUBLIC_DATABASE_CREATE',count(*)::text FROM public_db WHERE privilege_type='CREATE'
 UNION ALL SELECT 'PUBLIC_DATABASE_TEMP',count(*)::text FROM public_db WHERE privilege_type='TEMPORARY'
 UNION ALL SELECT 'USERS_TRIGGER_COUNT',count(*)::text FROM trigs
 UNION ALL SELECT 'USERS_TRIGGER_ENABLED_ORIGIN_COUNT',count(*)::text FROM trigs WHERE tgenabled='O'
 UNION ALL SELECT 'USERS_TRIGGER_ENABLED_ALWAYS_COUNT',count(*)::text FROM trigs WHERE tgenabled='A'
 UNION ALL SELECT 'USERS_TRIGGER_DISABLED_COUNT',count(*)::text FROM trigs WHERE tgenabled='D'
 UNION ALL SELECT 'USERS_TRIGGER_UPDATE_EVENT_COUNT',count(*)::text FROM trigs WHERE (tgtype::int & 16)<>0
 UNION ALL SELECT 'USERS_TRIGGER_SET_SHA256',encode(sha256(convert_to(coalesce(string_agg(
    tr_hash||'|'||fn_hash||'|'||tgenabled::text||'|'||tgtype::text,E'\n'
    ORDER BY tgname COLLATE "C"),''),'UTF8')),'hex') FROM trigs
 UNION ALL SELECT 'USERS_TRIGGER_'||row_number() OVER (ORDER BY tgname COLLATE "C")||'_DEFINITION_SHA256',tr_hash FROM trigs
 UNION ALL SELECT 'USERS_TRIGGER_'||row_number() OVER (ORDER BY tgname COLLATE "C")||'_FUNCTION_SHA256',fn_hash FROM trigs
 UNION ALL SELECT 'USERS_EXPRESSION_UNIQUE_COUNT',count(*)::text FROM idx
 UNION ALL SELECT 'USERS_EXACT_CASEFOLD_UNIQUE_COUNT',n::text FROM casefold
 UNION ALL SELECT 'USERS_EXPRESSION_UNIQUE_SET_SHA256',encode(sha256(convert_to(coalesce(string_agg(
    expr_hash||'|'||def_hash,E'\n' ORDER BY expr_hash COLLATE "C",def_hash COLLATE "C"),''),'UTF8')),'hex') FROM idx
 UNION ALL SELECT 'USERS_EXPRESSION_'||row_number() OVER (ORDER BY expr_hash COLLATE "C",def_hash COLLATE "C")||'_EXPR_SHA256',expr_hash FROM idx
 UNION ALL SELECT 'USERS_EXPRESSION_'||row_number() OVER (ORDER BY expr_hash COLLATE "C",def_hash COLLATE "C")||'_DEF_SHA256',def_hash FROM idx
 UNION ALL SELECT 'OWNER_VIEW_ELIGIBILITY','FIXED_PK_ACTIVE_SUPERADMIN_AND_NON_NULL_NONEMPTY_LOGIN_REQUIRED_NOT_TESTED'
 UNION ALL SELECT 'CAMPAIGN_RUNTIME_POLICY','UNVERIFIED'
 UNION ALL SELECT 'ACTIVATION','HOLD_NO_AUTHORITY_NO_CREDENTIAL_CHECK_NO_LOGIN_NO_WRITE'
) q ORDER BY label COLLATE "C";
ROLLBACK;
