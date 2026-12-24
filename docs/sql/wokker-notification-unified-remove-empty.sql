-- Only for an unused installation after rollback. Never drop claims or opt-ins.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
SELECT pg_advisory_xact_lock(681327401,74110393);
LOCK TABLE public.wokker_notification_outbox, public.wokker_notification_recipient_claims,
    public.wokker_notification_deliveries, public.wokker_native_push_devices,
    wokker_ios_news_queue.attempts, wokker_ios_news.subscriptions, wokker_push_policy.position_denials,
    wokker_work.installation, wokker_work.rollout, wokker_work.targets, wokker_work.schedule_subscriptions
    IN ACCESS EXCLUSIVE MODE;
DO $check$
BEGIN
    IF NOT EXISTS (SELECT FROM wokker_work.installation WHERE singleton AND paused AND cardinality(reserved)=0 AND NOT v7_points)
       OR EXISTS (SELECT FROM public.wokker_native_push_devices WHERE point_v7)
       OR EXISTS (SELECT FROM wokker_work.rollout)
       OR EXISTS (SELECT FROM wokker_work.targets)
       OR EXISTS (SELECT FROM wokker_work.schedule_subscriptions)
    THEN RAISE EXCEPTION 'Keep the installed notification schema and history'; END IF;
END
$check$;
DROP TRIGGER work_reserve ON wokker_work.rollout;
DROP TRIGGER work_guard ON public.wokker_notification_recipient_claims;
DROP TRIGGER work_guard_ios ON wokker_ios_news_queue.attempts;
DROP TRIGGER work_result ON public.wokker_notification_deliveries;
DROP TRIGGER work_binding ON public.wokker_native_push_devices;
DROP TRIGGER work_binding ON wokker_ios_news.subscriptions;
DROP TRIGGER work_binding ON wokker_work.schedule_subscriptions;
DROP TRIGGER work_capture ON public.wokker_notification_outbox;
DROP TRIGGER work_veto ON wokker_push_policy.position_denials;
DROP FUNCTION wokker_work.reserve(), wokker_work.guard_claim(), wokker_work.guard_ios_claim(), wokker_work.android_result(),
    wokker_work.rotate_binding(), wokker_work.capture(), wokker_work.veto(), wokker_work.windows(),
    wokker_work.android_open(bigint,bigint,text), wokker_work.ios_open(uuid,text,text),
    wokker_work.select_android_pilot(bigint,text), wokker_work.clear_android_pilot(bigint),
    wokker_work.android_news(bigint), wokker_work.android_schedule(date,bigint), wokker_work.ios_take(text,text,date),
    wokker_work.ios_finish(uuid,text), wokker_work.take(text,text,text,date),
    wokker_work.live(wokker_work.targets,text,text), wokker_work.identity_key(public.users),
    wokker_work.shifts(jsonb,bigint), wokker_work.v7_allowed(text,integer,boolean),
    wokker_work.v7_assignments(jsonb,public.users,text), wokker_work.v7_android_open(bigint,bigint,text),
    wokker_work.v7_ios_open(uuid,text);
ALTER TABLE public.wokker_native_push_devices DROP COLUMN binding, DROP COLUMN point_v7;
ALTER TABLE wokker_ios_news.subscriptions DROP COLUMN binding;
DROP TABLE wokker_work.schedule_subscriptions, wokker_work.targets, wokker_work.rollout, wokker_work.installation;
DROP SCHEMA wokker_work RESTRICT;
COMMIT;
