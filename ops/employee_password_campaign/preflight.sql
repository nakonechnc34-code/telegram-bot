-- Run through the actual app connection identity (not elevated admin). READ ONLY.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '2s';
SELECT current_user AS runtime_role, r.rolsuper AS is_superuser, r.rolbypassrls AS bypasses_rls
FROM pg_roles r WHERE r.rolname=current_user;
SELECT v.name, c.oid IS NOT NULL AS installed,
       c.relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user) AS runtime_owns_table,
       c.relrowsecurity AS row_security,
       c.relforcerowsecurity AS forced_row_security,
       row_security_active(c.oid) AS runtime_row_security_active,
       NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
                   WHERE a.grantee=0) AS public_revoked,
       (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid) AS policies,
       has_table_privilege(current_user,c.oid,'SELECT') AS may_select,
       has_table_privilege(current_user,c.oid,'INSERT') AS may_insert,
       has_table_privilege(current_user,c.oid,'UPDATE') AS may_update,
       has_table_privilege(current_user,c.oid,'DELETE') AS may_delete
FROM (VALUES ('wokker_employee_first_login'),('wokker_employee_password_campaign'),
             ('wokker_employee_password_campaign_members')) AS v(name)
LEFT JOIN pg_class c ON c.oid=to_regclass(v.name)
ORDER BY v.name;
-- This setting does NOT bypass RLS. PostgreSQL errors instead of returning
-- silently filtered counts, including if users itself has effective RLS.
SET LOCAL row_security = off;
SELECT row_security_active('users'::regclass) AS users_runtime_rls_active,
       has_column_privilege(current_user,'users','user_id','SELECT')
       AND has_column_privilege(current_user,'users','is_fired','SELECT')
       AND has_column_privilege(current_user,'users','is_super_admin','SELECT') AS may_read_eligibility;
SELECT count(*) FILTER (WHERE NOT is_fired AND NOT is_super_admin) AS eligible,
       count(*) FILTER (WHERE NOT is_fired AND is_super_admin) AS excluded_superadmins,
       count(*) FILTER (WHERE is_fired IS NULL OR is_super_admin IS NULL) AS unknown_account_flags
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
FROM users u
WHERE NOT u.is_fired AND NOT u.is_super_admin
  AND NOT EXISTS (SELECT 1 FROM wokker_employee_password_campaign_members m WHERE m.user_id=u.user_id);
SELECT count(*) AS open_individual_first_logins
FROM wokker_employee_first_login;
ROLLBACK;
-- SQL grants are not proof of effective RLS; test actual equivalent limited role in
-- isolated restored DB. Stop if current role is shared / elevated or any access is unproven.
