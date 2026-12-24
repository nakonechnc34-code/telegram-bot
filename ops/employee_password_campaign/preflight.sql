-- Run through the actual app connection identity (not elevated admin). READ ONLY.
BEGIN READ ONLY;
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
SELECT count(*) FILTER (WHERE NOT is_fired AND NOT is_super_admin) AS eligible,
       count(*) FILTER (WHERE NOT is_fired AND is_super_admin) AS excluded_superadmins
FROM users;
ROLLBACK;
-- SQL grants are not proof of effective RLS; test actual equivalent limited role in
-- isolated restored DB. Stop if current role is shared / elevated or any access is unproven.
