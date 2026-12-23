-- READ-ONLY: execute via actual backend session or backend's own get_conn().
-- Supabase SQL Editor is NOT proof of the backend's identity.
WITH target AS (
    SELECT n.oid AS schema_oid, n.nspowner AS schema_owner,
           c.oid AS table_oid, c.relowner AS table_owner,
           c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced
    FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid
    WHERE n.nspname='wokker_review_private' AND c.relname='roster_link_review'
      AND c.relkind='r'
), reference AS (
    SELECT c.oid AS table_oid,c.relowner
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname='wokker_schedule_snapshot' AND c.relkind='r'
)
SELECT current_user::text AS effective_role,
       session_user::text AS login_role,
       current_user=session_user AS same_login,
       r.rolsuper AS effective_superuser,
       r.rolbypassrls AS effective_bypass_rls,
       r.rolcreaterole AS effective_create_role,
       r.rolcreatedb AS effective_create_database,
       r.rolreplication AS effective_replication,
       EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid) AS has_direct_memberships,
       EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.roleid=r.oid) AS grants_runtime_to_other_roles,
       has_database_privilege(r.oid,current_database(),'CREATE') AS current_database_create,
       EXISTS(SELECT 1 FROM pg_database d WHERE d.datname=current_database() AND d.datdba=r.oid) AS current_database_owner,
       (SELECT relowner=r.oid FROM reference) AS owns_existing_snapshot,
       (SELECT has_table_privilege(r.oid, table_oid, 'SELECT') FROM reference) AS existing_snapshot_select,
       (SELECT has_table_privilege(r.oid, table_oid, 'INSERT') FROM reference) AS existing_snapshot_insert,
       EXISTS(SELECT 1 FROM pg_namespace WHERE nspname='wokker_review_private') AS private_schema_exists,
       EXISTS(SELECT 1 FROM target) AS private_table_exists,
       (SELECT schema_owner=r.oid FROM target) AS private_schema_owned,
       (SELECT table_owner=r.oid FROM target) AS private_table_owned,
       (SELECT pg_has_role(r.oid,table_owner,'MEMBER') FROM target) AS member_of_private_table_owner,
       (SELECT has_schema_privilege(r.oid,schema_oid,'USAGE') FROM target) AS private_schema_usage,
       (SELECT has_schema_privilege(r.oid,schema_oid,'CREATE') FROM target) AS private_schema_create,
       (SELECT has_table_privilege(r.oid,table_oid,'SELECT') FROM target) AS private_select,
       (SELECT has_table_privilege(r.oid,table_oid,'INSERT') FROM target) AS private_insert,
       (SELECT has_any_column_privilege(r.oid,table_oid,'UPDATE') FROM target) AS private_update,
       (SELECT has_table_privilege(r.oid,table_oid,'DELETE,TRUNCATE,TRIGGER,REFERENCES') FROM target) AS private_other_table_power,
       (SELECT rls_enabled FROM target) AS private_rls_enabled,
       (SELECT rls_forced FROM target) AS private_rls_forced
FROM pg_roles r WHERE r.rolname=current_user
