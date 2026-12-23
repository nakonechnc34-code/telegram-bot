-- Execute read-only after migration, using Supabase SQL Editor or a verified
-- administrative DB connection. Replace the ONE literal only with the proven
-- current_user from backend-role probe. Do not copy a URL or password here.
WITH expected AS (SELECT 'REPLACE_WITH_VERIFIED_BACKEND_ROLE'::name AS app_name),
target AS (
 SELECT n.oid AS schema_oid,n.nspowner AS schema_owner,n.nspacl,
        c.oid AS table_oid,c.relowner AS table_owner,c.relacl,
        c.relrowsecurity,c.relforcerowsecurity
 FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid
 WHERE n.nspname='wokker_review_private' AND c.relname='roster_link_review' AND c.relkind='r'
), app AS (
 SELECT r.* FROM pg_roles r,expected e WHERE r.rolname=e.app_name
), inspected AS (
 SELECT a.oid AS role_oid,a.rolname FROM app a
 UNION SELECT r.oid,r.rolname FROM pg_roles r
 WHERE r.rolname IN ('anon','authenticated','service_role','authenticator')
)
SELECT i.rolname::text AS role_name,
       i.role_oid=t.table_owner AS owns_table,
       i.role_oid=t.schema_owner AS owns_schema,
       pg_has_role(i.role_oid,t.table_owner,'MEMBER') AS member_of_table_owner,
       pg_has_role(i.role_oid,t.schema_owner,'MEMBER') AS member_of_schema_owner,
       pg_has_role(i.role_oid,a.oid,'MEMBER') AS member_of_app_role,
       has_schema_privilege(i.role_oid,t.schema_oid,'USAGE') AS schema_usage,
       has_schema_privilege(i.role_oid,t.schema_oid,'CREATE') AS schema_create,
       has_any_column_privilege(i.role_oid,t.table_oid,'SELECT') AS any_select,
       has_any_column_privilege(i.role_oid,t.table_oid,'INSERT') AS any_insert,
       has_any_column_privilege(i.role_oid,t.table_oid,'UPDATE') AS any_update,
       has_any_column_privilege(i.role_oid,t.table_oid,'REFERENCES') AS any_references,
       has_table_privilege(i.role_oid,t.table_oid,'DELETE,TRUNCATE,TRIGGER') AS other_table_power,
       (SELECT NOT r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolbypassrls FROM pg_roles r WHERE r.oid=t.table_owner) AS table_owner_nologin_nonbypass,
       t.schema_owner=t.table_owner AS same_schema_table_owner,
       a.rolcanlogin AND NOT a.rolsuper AND NOT a.rolbypassrls AND NOT a.rolcreaterole
          AND NOT a.rolcreatedb AND NOT a.rolreplication AS runtime_role_restricted,
       NOT EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=a.oid OR m.roleid=a.oid) AS runtime_no_role_memberships,
       NOT has_database_privilege(a.oid,current_database(),'CREATE') AND
          NOT EXISTS(SELECT 1 FROM pg_database d WHERE d.datname=current_database() AND d.datdba=a.oid) AS runtime_not_database_owner_or_creator,
       t.relrowsecurity AS rls_enabled,
       t.relforcerowsecurity AS rls_forced,
       EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgrelid=t.table_oid AND NOT g.tgisinternal
          AND g.tgname='roster_link_immutable' AND g.tgenabled IN ('O','A')) AS immutable_update_delete_trigger,
       EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgrelid=t.table_oid AND NOT g.tgisinternal
          AND g.tgname='roster_link_no_truncate' AND g.tgenabled IN ('O','A')) AS truncate_trigger,
       NOT EXISTS (SELECT 1 FROM pg_proc f WHERE f.pronamespace=t.schema_oid
          AND f.proname='reject_link_change' AND
          (f.prosecdef OR has_function_privilege(i.role_oid,f.oid,'EXECUTE')
           OR EXISTS(SELECT 1 FROM aclexplode(COALESCE(f.proacl,acldefault('f',f.proowner))) x WHERE x.grantee=0))) AS no_trigger_function_execute,
       NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(t.nspacl,acldefault('n',t.schema_owner))) x WHERE x.grantee=0) AS no_public_schema_acl,
       NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(t.relacl,acldefault('r',t.table_owner))) x WHERE x.grantee=0) AS no_public_table_acl,
       NOT EXISTS (SELECT 1 FROM pg_attribute c CROSS JOIN LATERAL aclexplode(c.attacl) x
           WHERE c.attrelid=t.table_oid AND c.attnum>0 AND NOT c.attisdropped AND x.grantee=0) AS no_public_column_acl,
       EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=t.table_oid AND p.polcmd='r' AND p.polname='roster_link_read' AND p.polpermissive
           AND p.polroles=ARRAY[a.oid] AND pg_get_expr(p.polqual,p.polrelid)='true') AS app_select_policy,
       EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=t.table_oid AND p.polcmd='a' AND p.polname='roster_link_insert' AND p.polpermissive
           AND p.polroles=ARRAY[a.oid] AND pg_get_expr(p.polwithcheck,p.polrelid)='true') AS app_insert_policy,
       NOT EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=t.table_oid
           AND (p.polroles<>ARRAY[a.oid] OR p.polcmd NOT IN ('r','a') OR NOT p.polpermissive))
       AND (SELECT count(*) FROM pg_policy p WHERE p.polrelid=t.table_oid)=2 AS only_app_select_insert_policies,
       NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolcanlogin AND NOT r.rolsuper
           AND r.oid NOT IN (a.oid,t.table_owner,t.schema_owner)
           AND (pg_has_role(r.oid,a.oid,'MEMBER') OR pg_has_role(r.oid,t.table_owner,'MEMBER')
                OR pg_has_role(r.oid,t.schema_owner,'MEMBER')
                OR has_schema_privilege(r.oid,t.schema_oid,'CREATE')
                OR has_any_column_privilege(r.oid,t.table_oid,'SELECT,INSERT,UPDATE,REFERENCES')
                OR has_table_privilege(r.oid,t.table_oid,'DELETE,TRUNCATE,TRIGGER'))) AS no_other_nonsuper_login_path
FROM inspected i CROSS JOIN target t CROSS JOIN app a
ORDER BY role_name
