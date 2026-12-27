-- Read-only catalogue inventory. Execute separately from the queue check.
-- Missing rows are explicit. Presence does not prove migration version or grants.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='2s';
WITH required_rel(name) AS (VALUES
 ('public.wokker_notification_outbox'),
 ('public.wokker_notification_recipient_claims'),
 ('public.wokker_notification_deliveries'),
 ('public.wokker_native_push_devices'),
 ('wokker_push_runtime.news_settings'),
 ('wokker_push_policy.position_matrix'),
 ('wokker_push_policy.position_denials'),
 ('wokker_push_policy.news_rollout'),
 ('wokker_push_policy.news_position_resume'),
 ('wokker_push_schedule.settings'),
 ('wokker_ios_news.subscriptions'),
 ('wokker_ios_news_queue.activation'),
 ('wokker_ios_news_queue.publications'),
 ('wokker_ios_news_queue.current_publications'),
 ('wokker_ios_news_queue.attempts'),
 ('wokker_work.installation'),
 ('wokker_work.rollout'),
 ('wokker_work.targets'),
 ('wokker_work.schedule_subscriptions')
), required_role(name) AS (VALUES
 ('wokker_push_news_definer'), ('wokker_push_schedule_definer'),
 ('wokker_push_news_sender'), ('wokker_push_schedule_sender'),
 ('wokker_push_ios_sender'), ('wokker_work_portal')
), required_column(schema_name,rel,name) AS (VALUES
 ('wokker_ios_news','subscriptions','consent_xid'),
 ('wokker_ios_news_queue','publications','capture_snapshot'),
 ('public','wokker_native_push_devices','binding'),
 ('wokker_ios_news','subscriptions','binding'),
 ('wokker_work','installation','v7_points'),
 ('wokker_work','installation','v7_android_version'),
 ('wokker_work','rollout','staff'),
 ('wokker_ios_news_queue','activation','staff')
)
SELECT jsonb_build_object(
 'server_version_num', current_setting('server_version_num')::integer,
 'relations', (SELECT jsonb_object_agg(r.name,
     jsonb_build_object('present',c.oid IS NOT NULL,
     'owner',pg_get_userbyid(c.relowner),'rls',c.relrowsecurity,'force_rls',c.relforcerowsecurity,
     'policy_count',CASE WHEN c.oid IS NOT NULL THEN
        (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid) END))
     FROM required_rel r LEFT JOIN pg_namespace n ON n.nspname=split_part(r.name,'.',1)
     LEFT JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=split_part(r.name,'.',2)),
 'roles', (SELECT jsonb_object_agg(r.name,
     jsonb_build_object('present',a.oid IS NOT NULL,'login',a.rolcanlogin,
     'superuser',a.rolsuper,'bypass_rls',a.rolbypassrls,
     'create_role',a.rolcreaterole,'create_db',a.rolcreatedb,
     'membership_count',CASE WHEN a.oid IS NOT NULL THEN
         (SELECT count(*) FROM pg_auth_members m WHERE m.member=a.oid) END))
     FROM required_role r LEFT JOIN pg_roles a ON a.rolname=r.name),
 -- This only proves the default-deny case with zero policies. A false result
 -- cannot establish that the definer is allowed by a policy or by all ACLs.
 'legacy_news', (SELECT jsonb_build_object(
     'take_news_present',p.oid IS NOT NULL,
     'take_news_owner',pg_get_userbyid(p.proowner),
     'take_news_security_definer',p.prosecdef,
     'settings_default_deny',CASE WHEN p.oid IS NOT NULL AND p.prosecdef AND c.oid IS NOT NULL THEN
        c.relrowsecurity AND NOT (a.rolsuper OR a.rolbypassrls)
        AND (c.relforcerowsecurity OR NOT pg_has_role(p.proowner,c.relowner,'USAGE'))
        AND NOT EXISTS(SELECT FROM pg_policy z WHERE z.polrelid=c.oid) END)
     FROM (SELECT to_regprocedure('wokker_push_runtime.take_news()') AS proc_oid,
                  to_regclass('wokker_push_runtime.news_settings') AS rel_oid) r
     LEFT JOIN pg_proc p ON p.oid=r.proc_oid
     LEFT JOIN pg_class c ON c.oid=r.rel_oid
     LEFT JOIN pg_roles a ON a.oid=p.proowner),
 -- Keep the existing unqualified JSON key for the public device table.
 'columns', (SELECT jsonb_object_agg(
     concat_ws('.',nullif(r.schema_name,'public'),r.rel,r.name),
     EXISTS(SELECT FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
         JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname=r.schema_name AND c.relname=r.rel
         AND a.attname=r.name AND a.attnum>0 AND NOT a.attisdropped))
     FROM required_column r)
) AS notification_inventory;
ROLLBACK;
