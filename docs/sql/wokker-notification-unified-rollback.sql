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
    -- No worker should have to run again after an interrupted shutdown.
    -- Only expire an already committed attempt from this queue. Never claim
    -- a new job, release a claim for retry or touch a legacy sender's lease.
    UPDATE public.wokker_notification_deliveries d SET state='uncertain',lease_until=NULL
      FROM wokker_work.targets t
      WHERE t.channel='android' AND t.state IN ('sending','uncertain')
        AND (d.outbox_id,d.user_id)=(t.event_id,t.uid)
        AND d.state='sending' AND d.lease_until<=clock_timestamp()
        AND (t.state='uncertain' OR t.lease_until<=clock_timestamp());
    UPDATE wokker_work.targets SET state='uncertain',lease_until=NULL
      WHERE channel='ios' AND state='sending' AND lease_until<=clock_timestamp();
    IF EXISTS (SELECT FROM wokker_work.targets WHERE state='sending')
       OR EXISTS (SELECT FROM public.wokker_notification_deliveries d
                  JOIN public.wokker_notification_outbox o ON o.id=d.outbox_id
                  WHERE o.kind IN ('news.published','schedule.published') AND d.state IN ('leased','sending'))
    THEN RAISE EXCEPTION 'Drain active attempts before rollback'; END IF;
    UPDATE wokker_work.targets SET state='suppressed' WHERE state='pending';
END
$pause$;
COMMIT;
