-- Optional, schema-only preparation on a verified restored copy: NEVER activation.
-- Requires the exact freshly installed, paused unified predecessor with no use.
-- The operator must be the iOS activation table owner or a verified trusted administrator.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
SELECT pg_advisory_xact_lock(681327401,74110393);
SELECT pg_advisory_xact_lock(681327401,74110392);
LOCK TABLE wokker_work.installation,wokker_work.rollout,wokker_work.targets,
    wokker_ios_news_queue.activation IN ACCESS EXCLUSIVE MODE;
DO $prepare$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_class WHERE oid='wokker_ios_news_queue.activation'::regclass
                   AND relrowsecurity AND NOT row_security_active(oid))
       OR EXISTS (SELECT FROM pg_class WHERE oid IN (
                   'wokker_work.installation'::regclass,'wokker_work.rollout'::regclass,
                   'wokker_work.targets'::regclass) AND row_security_active(oid))
       OR NOT EXISTS (SELECT FROM wokker_work.installation WHERE singleton AND paused
                  AND android_uid IS NULL AND cardinality(reserved)=0 AND NOT v7_points)
       OR EXISTS (SELECT FROM wokker_work.rollout)
       OR EXISTS (SELECT FROM wokker_work.targets)
       OR EXISTS (SELECT FROM wokker_ios_news_queue.activation)
       OR EXISTS (SELECT FROM pg_attribute WHERE attrelid='wokker_ios_news_queue.activation'::regclass
                  AND attname='staff' AND NOT attisdropped)
       OR NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='wokker_ios_news_queue.activation'::regclass
                      AND conname='activation_check' AND contype='c' AND convalidated)
    THEN RAISE EXCEPTION 'Unsafe or already prepared iOS activation schema'; END IF;
    -- Match the reviewed conditional DDL in staff-activate.sql exactly.
    -- No activation row is inserted, changed or deleted here.
    ALTER TABLE wokker_ios_news_queue.activation
        ADD COLUMN staff boolean NOT NULL DEFAULT false,
        DROP CONSTRAINT activation_check,
        ADD CONSTRAINT work_news_window CHECK (ends_at>starts_at AND
            ((staff AND ends_at='infinity'::timestamptz) OR
             (NOT staff AND ends_at<=starts_at+interval '7 days')));
END
$prepare$;
COMMIT;
