-- Only for separate, empty staging database; prerequisites #467.
BEGIN;
DO $$ BEGIN
    IF current_database() <> 'wokker_ios_pilot' THEN
        RAISE EXCEPTION 'isolated pilot database required';
    END IF;
END $$;
CREATE TABLE wokker_ios_news_queue.pilot (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    news_id integer NOT NULL,
    user_id bigint NOT NULL,
    expires_at timestamptz NOT NULL,
    used_at timestamptz
);
ALTER TABLE wokker_ios_news_queue.pilot ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_ios_news_queue.pilot FROM PUBLIC;

CREATE FUNCTION wokker_ios_news_queue.claim_pilot()
RETURNS TABLE(endpoint text, p256dh text, auth text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    cfg wokker_ios_news_queue.pilot%ROWTYPE;
    target record;
BEGIN
    IF current_database() <> 'wokker_ios_pilot' THEN RETURN; END IF;
    SELECT * INTO cfg FROM wokker_ios_news_queue.pilot WHERE singleton FOR UPDATE;
    IF NOT FOUND OR cfg.used_at IS NOT NULL OR cfg.expires_at <= clock_timestamp()
        OR cfg.expires_at >= clock_timestamp() + interval '30 minutes'
        THEN RETURN; END IF;
    BEGIN
        SELECT * INTO target FROM wokker_ios_news_queue.claim_news(cfg.news_id,cfg.user_id);
        IF NOT FOUND THEN RETURN; END IF;
        -- The inner admission locks source/account/session first. NOWAIT prevents
        -- waiting on concurrent enrollment while holding those row locks.
        LOCK TABLE wokker_ios_news.subscriptions IN SHARE MODE NOWAIT;
        IF (SELECT count(*) FROM wokker_ios_news.subscriptions) <> 1
            OR NOT EXISTS (
                SELECT FROM wokker_ios_news.subscriptions s
                JOIN public.web_sessions w ON w.token=s.session_key AND w.user_id=cfg.user_id
            ) OR cfg.expires_at <= clock_timestamp()
            THEN RAISE SQLSTATE 'W0001' USING MESSAGE = 'pilot scope no longer valid';
        END IF;
    EXCEPTION WHEN lock_not_available OR SQLSTATE 'W0001' THEN
        -- Nested transaction rolls back the inner admission too.
        RETURN;
    END;
    UPDATE wokker_ios_news_queue.pilot SET used_at=clock_timestamp() WHERE singleton;
    RETURN QUERY SELECT target.endpoint,target.p256dh,target.auth;
END $$;
REVOKE ALL ON FUNCTION wokker_ios_news_queue.claim_pilot() FROM PUBLIC;
COMMIT;
