-- Stop all old and new processes first. Keep receipts, consent generations
-- and channel reservations intact. Running the installer cannot undo this pause.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
SELECT pg_advisory_xact_lock(681327401,74110393);
SELECT pg_advisory_xact_lock(681327401,74110392);
DO $pause$
BEGIN
    UPDATE wokker_work.installation SET paused=true WHERE singleton;
    IF NOT FOUND THEN RAISE EXCEPTION 'Unknown notification installation'; END IF;
    IF EXISTS (SELECT FROM wokker_work.targets WHERE state='sending')
       OR EXISTS (SELECT FROM public.wokker_notification_deliveries d
                  JOIN public.wokker_notification_outbox o ON o.id=d.outbox_id
                  WHERE o.kind IN ('news.published','schedule.published') AND d.state IN ('leased','sending'))
    THEN RAISE EXCEPTION 'Drain active attempts before rollback'; END IF;
    UPDATE wokker_work.targets SET state='suppressed' WHERE state='pending';
END
$pause$;
COMMIT;
