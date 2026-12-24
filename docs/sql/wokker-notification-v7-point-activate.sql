-- Manual future operator preflight: exact production version must be approved.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
SELECT pg_advisory_xact_lock(681327401,74110393);
DO $release$
DECLARE approved_version integer := current_setting('wokker_work.v7_version')::integer;
BEGIN
    PERFORM FROM wokker_work.installation WHERE singleton AND paused AND android_uid IS NULL FOR UPDATE;
    IF NOT FOUND OR approved_version<=18 OR approved_version>2100000000
        OR EXISTS(SELECT FROM wokker_work.rollout)
        OR EXISTS(SELECT FROM wokker_work.targets WHERE state IN ('pending','sending'))
        OR EXISTS(SELECT FROM public.wokker_notification_deliveries WHERE state IN ('ready','leased','sending'))
    THEN RAISE EXCEPTION 'Pause and drain, confirm exact compatible Android version before V7'; END IF;
    UPDATE wokker_work.installation SET v7_points=true,v7_android_version=approved_version WHERE singleton;
END
$release$;
COMMIT;
