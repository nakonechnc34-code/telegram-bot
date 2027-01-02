\set ON_ERROR_STOP on
INSERT INTO central_employee.web_sessions VALUES(repeat('a',64),1,now()-interval '1 hour');
SET ROLE wokker_native_admin_session;
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM central_employee.resolve_session(repeat('a',64)) WHERE user_id=1 AND full_name='owner')
 OR EXISTS(SELECT FROM central_employee.resolve_session(repeat('b',64)))
 THEN RAISE EXCEPTION 'FIXTURE_ADMIN_AUTH'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN
 IF (SELECT count(*) FROM pg_roles WHERE rolname='wokker_native_admin_session' AND NOT rolcanlogin AND rolconnlimit=0)<>1
 OR has_any_column_privilege('wokker_native_admin_session','public.users','SELECT,INSERT,UPDATE,REFERENCES')
 OR has_any_column_privilege('wokker_native_admin_session','central_employee.web_sessions','SELECT,INSERT,UPDATE,REFERENCES')
 OR has_function_privilege('wokker_native_admin_session','central_employee.login_lookup(text)','EXECUTE')
 OR has_function_privilege('wokker_native_admin_session','central_employee.logout_session(text)','EXECUTE')
 OR NOT EXISTS(SELECT FROM central_employee.web_sessions WHERE token=repeat('a',64) AND last_used_at>now()-interval '1 minute')
 OR (SELECT count(*) FROM public.users)<>1
 THEN RAISE EXCEPTION 'FIXTURE_ADMIN_ACL'; END IF;
END $$;
SELECT 'ADMIN_SESSION_ROLE_PG17_EXISTING_RESOLVER_ONLY_OK';
