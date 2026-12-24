-- Manual release action, never an application migration. Same trusted, dedicated
-- DB session: set wokker_work.start_at (future ISO timestamp with offset) and
-- wokker_work.first_day (existing publication boundary). No pilot names or IDs.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
SELECT pg_advisory_xact_lock(681327401,74110393);
SELECT pg_advisory_xact_lock(681327401,74110392);
DO $release$
DECLARE
    start_at timestamptz := current_setting('wokker_work.start_at')::timestamptz;
    first_day date := current_setting('wokker_work.first_day')::date;
BEGIN
    PERFORM FROM wokker_work.installation WHERE singleton AND paused AND android_uid IS NULL FOR UPDATE;
    IF NOT FOUND OR NOT isfinite(start_at) OR start_at<=clock_timestamp()
       OR NOT isfinite(first_day)
       OR EXISTS (SELECT FROM wokker_work.rollout)
       OR EXISTS (SELECT FROM wokker_work.targets WHERE state IN ('pending','sending'))
       -- Existing legacy deliveries do not have a wokker_work target. Preserve
       -- their durable claim/receipt and refuse cutover while one is unresolved.
       OR EXISTS (SELECT FROM public.wokker_notification_deliveries WHERE state IN ('ready','leased','sending'))
       OR NOT EXISTS (SELECT FROM wokker_push_policy.position_matrix WHERE singleton)
       OR EXISTS (SELECT FROM wokker_push_schedule.settings WHERE first_publication_day<>first_day)
    THEN RAISE EXCEPTION 'Pause, close old windows, drain attempts and check the publication date'; END IF;

    -- The original seven-day maximum remains intact for every pilot generation.
    -- Only a new, explicit staff generation can be open-ended.
    IF NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid='wokker_ios_news_queue.activation'::regclass
                   AND attname='staff' AND NOT attisdropped) THEN
        ALTER TABLE wokker_ios_news_queue.activation
            ADD COLUMN staff boolean NOT NULL DEFAULT false,
            DROP CONSTRAINT activation_check,
            ADD CONSTRAINT work_news_window CHECK (ends_at>starts_at AND
                ((staff AND ends_at='infinity'::timestamptz) OR
                 (NOT staff AND ends_at<=starts_at+interval '7 days')));
    END IF;
    DELETE FROM wokker_ios_news_queue.activation WHERE singleton;
    INSERT INTO wokker_ios_news_queue.activation(starts_at,ends_at,staff)
        VALUES (start_at,'infinity',true);
    INSERT INTO wokker_push_runtime.news_settings(singleton,activated_at) VALUES(true,start_at)
        ON CONFLICT(singleton) DO UPDATE SET activated_at=excluded.activated_at;
    INSERT INTO wokker_push_policy.news_rollout(singleton,activated_at) VALUES(true,start_at)
        ON CONFLICT(singleton) DO UPDATE SET activated_at=excluded.activated_at;
    INSERT INTO wokker_push_schedule.settings(singleton,activated_at,first_publication_day)
        VALUES(true,start_at,first_day)
        ON CONFLICT(singleton) DO UPDATE SET activated_at=excluded.activated_at;
    INSERT INTO wokker_work.rollout(channel,kind,staff,starts_at,ends_at,cancellations_from)
        SELECT ch,topic,true,start_at,'infinity',CASE WHEN topic='schedule.published' THEN start_at END
        FROM unnest(ARRAY['android','ios']) ch
        CROSS JOIN unnest(ARRAY['news.published','schedule.published']) topic;
    IF start_at<=clock_timestamp() THEN RAISE EXCEPTION 'Choose a future cutoff'; END IF;
    UPDATE wokker_work.installation SET paused=false WHERE singleton;
END
$release$;
COMMIT;
