\set ON_ERROR_STOP on
SET ROLE wokker_mobile_personal_reader;
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
DO $$
BEGIN
 IF NOT EXISTS(SELECT FROM wokker_mobile_personal.profile(repeat('a',64)) WHERE actor_user_id=1
   AND full_name='owner' AND phone='+70000000001' AND birth_date='1990-01-02' AND hire_date='2020-03-04'
   AND restaurant='Fixture A' AND work_restaurants=ARRAY['Fixture A','Fixture B'])
 OR NOT EXISTS(SELECT FROM wokker_mobile_personal.profile(repeat('b',64)) WHERE actor_user_id=2 AND phone='+70000000002')
 OR (SELECT count(*) FROM wokker_mobile_personal.directory(repeat('a',64)))<>3
 OR EXISTS(SELECT FROM wokker_mobile_personal.directory(repeat('a',64)) WHERE actor_user_id<>1 OR key IN ('z','office'))
 OR EXISTS(SELECT FROM wokker_mobile_personal.profile('invalid'))
 OR EXISTS(SELECT FROM wokker_mobile_personal.profile(repeat('c',64)))
 OR EXISTS(SELECT FROM wokker_mobile_personal.profile(repeat('d',64)))
 OR EXISTS(SELECT FROM wokker_mobile_personal.profile(repeat('e',64)))
 OR EXISTS(SELECT FROM wokker_mobile_personal.profile(repeat('f',64)))
 OR EXISTS(SELECT FROM wokker_mobile_personal.directory(repeat('f',64)))
 THEN RAISE EXCEPTION 'FIXTURE_SCOPE_HOLD'; END IF;
 IF has_column_privilege('public.users','password_hash','SELECT') OR has_any_column_privilege('public.users','SELECT,INSERT,UPDATE,REFERENCES')
 OR has_any_column_privilege('public.restaurants','SELECT,INSERT,UPDATE,REFERENCES')
 OR has_function_privilege('wokker_mobile_personal.actor(text)','EXECUTE')
 THEN RAISE EXCEPTION 'FIXTURE_ACL_HOLD'; END IF;
END $$;
ROLLBACK;
RESET ROLE;
DO $$
BEGIN
 IF EXISTS((SELECT * FROM central_employee.web_sessions EXCEPT SELECT * FROM public.fixture_session_snapshot)
  UNION ALL (SELECT * FROM public.fixture_session_snapshot EXCEPT SELECT * FROM central_employee.web_sessions))
 THEN RAISE EXCEPTION 'FIXTURE_SESSION_MUTATED'; END IF;
 IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('wokker_mobile_personal_owner','wokker_mobile_personal_reader') AND NOT rolcanlogin AND rolconnlimit=0)<>2
 OR has_any_column_privilege('wokker_mobile_personal_reader','central_employee.web_sessions','SELECT,INSERT,UPDATE,REFERENCES')
 OR has_function_privilege('wokker_mobile_personal_reader','central_employee.resolve_session(text)','EXECUTE')
 OR has_column_privilege('wokker_mobile_personal_owner','public.users','password_hash','SELECT')
 OR has_any_column_privilege('wokker_mobile_personal_owner','public.users','INSERT,UPDATE,REFERENCES')
 OR has_any_column_privilege('wokker_mobile_personal_owner','central_employee.web_sessions','INSERT,UPDATE,REFERENCES')
 THEN RAISE EXCEPTION 'FIXTURE_OWNER_ACL_HOLD'; END IF;
END $$;
SELECT 'PERSONAL_SOURCE_PG17_SELF_CONTACTS_NO_SESSION_WRITES_OK';
