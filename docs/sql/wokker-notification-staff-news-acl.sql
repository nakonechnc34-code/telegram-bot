-- Optional supplement to #678. Catalog only. No function calls to application code.
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL statement_timeout = '5s';
SET LOCAL lock_timeout = '500ms';
WITH actors AS (
    SELECT name, r.oid, r.rolcanlogin, r.rolsuper, r.rolbypassrls,
           r.rolcreaterole, r.rolcreatedb, r.rolreplication,
           (SELECT count(*) FROM pg_auth_members WHERE roleid=r.oid OR member=r.oid) AS memberships
    FROM (VALUES ('wokker_push_news_definer'), ('wokker_push_news_sender')) v(name)
    LEFT JOIN pg_roles r ON r.rolname=v.name
), targets AS (
    SELECT name, to_regclass(name) AS id FROM (VALUES
        ('wokker_push_runtime.news_settings'), ('public.news'), ('public.users'),
        ('public.web_sessions'), ('public.wokker_native_push_devices'),
        ('public.wokker_notification_outbox'), ('public.wokker_notification_recipient_claims'),
        ('public.wokker_notification_deliveries')
    ) v(name)
), routines AS (
    SELECT signature, to_regprocedure(signature) AS id FROM (VALUES
        ('wokker_push_runtime.take_news()'),
        ('wokker_push_runtime.finish_news(bigint,bigint,bigint,text)'),
        ('wokker_push_runtime.take_news_with_position_policy()')
    ) v(signature)
)
SELECT jsonb_object_agg(a.name, jsonb_build_object(
    'role', to_jsonb(a) - 'oid' || jsonb_build_object('present',a.oid IS NOT NULL),
    'functions', (SELECT jsonb_object_agg(f.signature, jsonb_build_object(
        'present',p.oid IS NOT NULL, 'owned',p.proowner=a.oid, 'definer',p.prosecdef,
        'fixed_path',p.proconfig=ARRAY['search_path=pg_catalog'],
        'execute',has_function_privilege(a.oid,p.oid,'EXECUTE'),
        'unexpected_execute',EXISTS (
            SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
            WHERE x.privilege_type='EXECUTE' AND x.grantee<>p.proowner
              AND NOT EXISTS (SELECT FROM actors s WHERE s.name='wokker_push_news_sender' AND s.oid=x.grantee)),
        'definition_sha256',encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex')
    )) FROM routines f LEFT JOIN pg_proc p ON p.oid=f.id),
    'tables', (SELECT jsonb_object_agg(t.name,jsonb_build_object(
        'present',c.oid IS NOT NULL, 'kind',c.relkind, 'rls',c.relrowsecurity, 'force',c.relforcerowsecurity,
        'owner_rights',pg_has_role(a.oid,c.relowner,'USAGE'),
        'schema_usage',has_schema_privilege(a.oid,c.relnamespace,'USAGE'),
        'schema_create',has_schema_privilege(a.oid,c.relnamespace,'CREATE'),
        'destructive',has_table_privilege(a.oid,c.oid,'DELETE,TRUNCATE,TRIGGER'),
        'policies',(SELECT count(*) FROM pg_policy WHERE polrelid=c.oid),
        'columns',(SELECT jsonb_object_agg(b.attname,jsonb_build_object(
            'type',format_type(b.atttypid,b.atttypmod),'required',b.attnotnull,
            'read',has_column_privilege(a.oid,c.oid,b.attnum,'SELECT'),
            'insert',has_column_privilege(a.oid,c.oid,b.attnum,'INSERT'),
            'update',has_column_privilege(a.oid,c.oid,b.attnum,'UPDATE')
        )) FROM pg_attribute b WHERE b.attrelid=c.oid AND b.attnum>0 AND NOT b.attisdropped)
    )) FROM targets t LEFT JOIN pg_class c ON c.oid=t.id)
)) FROM actors a;
ROLLBACK;
