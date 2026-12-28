-- READ ONLY. Operator preflight after 065/067/068, using the actual WOKKER
-- runtime connection identity, never an elevated dashboard role.
-- Run with psql ON_ERROR_STOP=1. Do not execute if any target table is missing.
-- No raw account identifiers, passwords, hashes, session tokens or role names
-- are returned. This is supplementary to the existing 3-table runtime report.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '2s';
SET LOCAL lock_timeout = '1s';
SELECT current_schema() AS runtime_schema, NOT r.rolsuper AS not_superuser,
       NOT r.rolbypassrls AS not_bypassrls,
       COALESCE(current_schema() IS NOT NULL
           AND left(current_schema(),3)<>'pg_' AND current_schema()<>'information_schema'
           AND current_schemas(false)=ARRAY[current_schema()::name]
           AND pg_my_temp_schema()=0
           AND has_schema_privilege(current_user,current_schema(),'USAGE')
           AND has_schema_privilege(current_user,current_schema(),'CREATE')
           AND EXISTS (
               SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
               JOIN pg_attribute a ON a.attrelid=c.oid
               WHERE n.nspname=current_schema() AND c.relname='users' AND c.relkind='r'
                 AND a.attname='user_id' AND a.attnum>0 AND NOT a.attisdropped
                 AND has_column_privilege(current_user,c.oid,a.attnum,'REFERENCES')
           ),false) AS fresh_install_schema_ready
FROM pg_roles r WHERE r.rolname=current_user;

SELECT v.name, c.oid IS NOT NULL AS installed,
       c.relnamespace=to_regnamespace(current_schema()) AS in_runtime_schema,
       c.relkind='r' AS regular_table,
       c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user) AS runtime_owns_table,
       c.relrowsecurity AS row_security,
       c.relforcerowsecurity AS forced_row_security,
       row_security_active(c.oid) AS runtime_row_security_active,
       (SELECT count(*) FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
        WHERE a.grantee=0) AS public_acl_entries,
       (SELECT count(*) FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
        WHERE a.grantee<>c.relowner AND a.grantee<>0) AS non_owner_acl_entries,
       (SELECT count(*) FROM pg_attribute ca CROSS JOIN LATERAL aclexplode(ca.attacl) a
        WHERE ca.attrelid=c.oid AND ca.attnum>0 AND NOT ca.attisdropped
          AND a.grantee<>c.relowner) AS non_owner_column_acl_entries,
       (SELECT count(*) FROM pg_depend d JOIN pg_class s ON s.oid=d.objid
        WHERE d.refobjid=c.oid AND d.classid='pg_catalog.pg_class'::regclass
          AND d.refclassid='pg_catalog.pg_class'::regclass AND s.relkind='S') AS owned_sequences,
       (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid) AS policies,
       (SELECT count(*) FROM pg_roles r WHERE r.rolname IN ('anon','authenticated','service_role')
          AND has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
          AS data_api_roles_with_privileges,
       (SELECT count(*) FROM pg_roles r WHERE r.rolname IN ('anon','authenticated','service_role')
          AND pg_has_role(r.oid,c.relowner,'MEMBER')) AS data_api_owner_memberships,
       (SELECT count(*) FROM pg_roles r WHERE r.rolname IN ('anon','authenticated','service_role')
          AND EXISTS (SELECT FROM pg_attribute ca WHERE ca.attrelid=c.oid
            AND ca.attnum>0 AND NOT ca.attisdropped
            AND has_column_privilege(r.oid,c.oid,ca.attnum,'SELECT,INSERT,UPDATE,REFERENCES')))
          AS data_api_roles_with_column_privileges,
       CASE WHEN current_setting('server_version_num')::integer >= 170000 THEN
          (SELECT count(*) FROM pg_roles r WHERE r.rolname IN ('anon','authenticated','service_role')
             AND has_table_privilege(r.oid,c.oid,'MAINTAIN'))
          ELSE 0 END AS data_api_roles_with_maintain,
       has_table_privilege(current_user,c.oid,'SELECT') AS may_select,
       has_table_privilege(current_user,c.oid,'INSERT') AS may_insert,
       has_table_privilege(current_user,c.oid,'UPDATE') AS may_update,
       has_table_privilege(current_user,c.oid,'DELETE') AS may_delete
FROM (VALUES ('wokker_employee_first_login'),('wokker_employee_password_campaign'),
             ('wokker_employee_password_campaign_members'),('wokker_employee_browser_challenge')) AS v(name)
LEFT JOIN pg_class c ON c.oid=to_regclass(v.name)
ORDER BY v.name;

-- Existing authorization stores must already permit the exact runtime writes.
-- These are metadata-only checks, never reads of password_hash/token values.
SELECT v.name, c.oid IS NOT NULL AS installed,
       c.relnamespace=to_regnamespace(current_schema()) AS in_runtime_schema,
       row_security_active(c.oid) AS runtime_row_security_active,
       CASE WHEN v.name='admin_audit' THEN true
            ELSE has_column_privilege(current_user,c.oid,'user_id','SELECT') END AS may_select_user_id,
       CASE WHEN v.name='users' THEN has_table_privilege(current_user,c.oid,'SELECT')
            ELSE true END AS may_read_account,
       CASE WHEN v.name='users' THEN has_column_privilege(current_user,c.oid,'password_hash','UPDATE')
            ELSE true END AS may_update_password,
       CASE WHEN v.name IN ('web_sessions','admin_audit') THEN has_table_privilege(current_user,c.oid,'INSERT')
            ELSE true END AS may_insert_required,
       CASE WHEN v.name IN ('web_sessions','sales_sessions','timesheet_sessions','control_sessions')
            THEN has_table_privilege(current_user,c.oid,'DELETE') ELSE true END AS may_revoke_required
FROM (VALUES ('users'),('web_sessions'),('sales_sessions'),('timesheet_sessions'),
             ('control_sessions'),('admin_audit')) AS v(name)
LEFT JOIN pg_class c ON c.oid=to_regclass(v.name)
ORDER BY v.name;

-- This does not bypass RLS; PostgreSQL errors if a policy would filter rows.
SET LOCAL row_security = off;
SELECT count(*) FILTER (WHERE NOT is_fired AND NOT is_super_admin) AS eligible,
       count(*) FILTER (WHERE NOT is_fired AND is_super_admin) AS excluded_superadmins,
       count(*) FILTER (WHERE is_fired IS NULL OR is_super_admin IS NULL) AS unknown_account_flags,
       count(*) FILTER (WHERE NOT is_fired AND NOT is_super_admin
                           AND (login IS NULL OR lower(login) !~ '^[a-z]{3}[0-9]{2}$'))
           AS invalid_eligible_logins,
       (SELECT count(*) FROM (
           SELECT lower(login)
           FROM users
           GROUP BY lower(login)
           HAVING count(*)>1 AND bool_or(NOT is_fired AND NOT is_super_admin)
       ) collisions) AS eligible_login_collision_groups
FROM users;

SELECT EXISTS (SELECT 1 FROM wokker_employee_password_campaign) AS already_started,
       count(*) AS enrolled,
       count(*) FILTER (WHERE m.completed_at IS NULL) AS pending,
       count(*) FILTER (WHERE m.completed_at IS NOT NULL) AS completed,
       count(*) FILTER (WHERE u.is_super_admin IS TRUE) AS enrolled_superadmins,
       count(*) FILTER (WHERE u.is_fired IS TRUE) AS enrolled_fired,
       count(*) FILTER (WHERE u.user_id IS NULL OR u.is_super_admin IS NULL OR u.is_fired IS NULL)
           AS unknown_member_status
FROM wokker_employee_password_campaign_members m
LEFT JOIN users u ON u.user_id=m.user_id;

SELECT count(*) AS eligible_not_enrolled
FROM users u WHERE NOT u.is_fired AND NOT u.is_super_admin
AND NOT EXISTS (SELECT 1 FROM wokker_employee_password_campaign_members m WHERE m.user_id=u.user_id);

SELECT (SELECT count(*) FROM wokker_employee_first_login) AS open_individual_first_logins,
       (SELECT count(*) FROM wokker_employee_browser_challenge) AS challenge_rows,
       (SELECT count(*) FROM wokker_employee_browser_challenge WHERE expires_at>clock_timestamp()) AS live_challenges;
ROLLBACK;
-- Any missing/NULL/failed check means STOP. See the separate launch checklist.
