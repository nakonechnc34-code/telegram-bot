-- Read-only preflight AFTER the reviewed unified schema exists.
-- Requires complete inspection privileges. No event, employee or device identifiers.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='2s';
SET LOCAL row_security=off;
SELECT jsonb_build_object(
 'installation',(SELECT jsonb_build_object(
     'paused',paused,'no_android_pilot',android_uid IS NULL,
     'reserved_channels',cardinality(reserved),
     'v7_points',v7_points,'v7_android_version',v7_android_version)
     FROM wokker_work.installation WHERE singleton),
 'windows',(SELECT count(*) FROM wokker_work.rollout),
 'open_windows',(SELECT count(*) FROM wokker_work.rollout
     WHERE starts_at<=statement_timestamp() AND ends_at>statement_timestamp()),
 'targets_unresolved',EXISTS(SELECT FROM wokker_work.targets WHERE state IN ('pending','sending')),
 'legacy_unresolved',EXISTS(SELECT FROM public.wokker_notification_deliveries
     WHERE state IN ('ready','leased','sending')),
 'matrix_present',EXISTS(SELECT FROM wokker_push_policy.position_matrix WHERE singleton),
 'publication_day',(SELECT first_publication_day FROM wokker_push_schedule.settings WHERE singleton)
) AS notification_window_preflight;
ROLLBACK;
