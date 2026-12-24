-- Optional, after the installer. Only for the existing trusted backend that
-- already processes the authenticated mobile session and News subscriptions.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
SELECT pg_advisory_xact_lock(681327401,74110393);
DO $check$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='wokker_work_portal'
                   AND NOT (rolsuper OR rolbypassrls OR rolcanlogin OR rolcreaterole OR rolcreatedb OR rolreplication))
       OR EXISTS (SELECT FROM pg_roles WHERE rolname IN
          ('wokker_push_news_sender','wokker_push_schedule_sender','wokker_push_ios_sender')
          AND pg_has_role(oid,'wokker_work_portal','MEMBER'))
    THEN RAISE EXCEPTION 'Unsafe notification portal role'; END IF;
END
$check$;
GRANT USAGE ON SCHEMA wokker_work TO wokker_work_portal;
GRANT EXECUTE ON FUNCTION wokker_work.windows(), wokker_work.android_open(bigint,bigint,text),
      wokker_work.ios_open(uuid,text,text),wokker_work.v7_android_open(bigint,bigint,text),
      wokker_work.v7_ios_open(uuid,text) TO wokker_work_portal;
GRANT SELECT(session_key,endpoint,p256dh,auth), INSERT(session_key,endpoint,p256dh,auth),
      UPDATE(endpoint,p256dh,auth,consented_at,point_v7), DELETE
      ON wokker_work.schedule_subscriptions TO wokker_work_portal;
DROP POLICY IF EXISTS portal_consent ON wokker_work.schedule_subscriptions;
CREATE POLICY portal_consent ON wokker_work.schedule_subscriptions TO wokker_work_portal
    USING (true) WITH CHECK (true);
COMMIT;
