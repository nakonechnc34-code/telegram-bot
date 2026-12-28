-- Fixture-only precondition, not an installer. No legacy ALTER/GRANT/REVOKE.
DO $guard$
BEGIN
 IF current_database()<>'wokker_push_acl_ci' OR session_user<>'ci' OR current_user<>'wk_acl_owner'
 OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
 OR current_schema()<>'public' OR to_regnamespace('wokker_ios_news') IS NOT NULL
 THEN RAISE EXCEPTION 'fixture-only guard'; END IF;
 IF EXISTS (
   SELECT FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) a
   WHERE d.defaclrole=(SELECT oid FROM pg_roles WHERE rolname=current_user)
     AND (d.defaclnamespace=0 OR d.defaclnamespace='public'::regnamespace)
     AND a.grantee<>d.defaclrole
 ) THEN RAISE EXCEPTION 'unsafe default ACL'; END IF;
 IF NOT EXISTS (
   SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND c.relname='web_sessions'
   AND c.relowner=(SELECT oid FROM pg_roles WHERE rolname='ci')
   AND c.relrowsecurity
 ) THEN RAISE EXCEPTION 'fixture source mismatch'; END IF;
END
$guard$;
