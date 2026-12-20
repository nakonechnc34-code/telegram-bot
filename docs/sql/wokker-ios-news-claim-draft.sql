-- Prerequisites: enrollment (#463) and publication queue (#465), both OFF.
-- Requires PostgreSQL 14+; no automatic installation or role grants.
BEGIN;

ALTER TABLE wokker_ios_news.subscriptions
    ADD COLUMN consent_xid xid8,
    ALTER COLUMN consent_xid SET DEFAULT pg_current_xact_id();
ALTER TABLE wokker_ios_news_queue.publications
    ADD COLUMN capture_snapshot pg_snapshot,
    ALTER COLUMN capture_snapshot SET DEFAULT pg_current_snapshot();

-- Older rows deliberately keep NULL and cannot be claimed. Clicking enable
-- after this migration gives an old subscription a fresh consent generation.
CREATE FUNCTION wokker_ios_news.set_consent_generation()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF OLD.consent_xid IS NOT NULL AND
           (OLD.endpoint, OLD.p256dh, OLD.auth) = (NEW.endpoint, NEW.p256dh, NEW.auth) THEN
            NEW.consent_xid := OLD.consent_xid;
            NEW.consented_at := OLD.consented_at;
            RETURN NEW;
        END IF;
    END IF;
    NEW.consent_xid := pg_current_xact_id();
    NEW.consented_at := clock_timestamp();
    RETURN NEW;
END $$;
CREATE TRIGGER wokker_ios_news_consent_generation
    BEFORE INSERT OR UPDATE ON wokker_ios_news.subscriptions
    FOR EACH ROW EXECUTE FUNCTION wokker_ios_news.set_consent_generation();
REVOKE ALL ON FUNCTION wokker_ios_news.set_consent_generation() FROM PUBLIC;

CREATE TABLE wokker_ios_news_queue.attempts (
    news_id integer NOT NULL,
    user_id bigint NOT NULL,
    admitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (news_id, user_id)
);
ALTER TABLE wokker_ios_news_queue.attempts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_ios_news_queue.attempts FROM PUBLIC;

-- Current staff.open permits every role except guest. Mirror its whitespace
-- normalization; also deny the guest label if is_super_admin was set in error.
CREATE FUNCTION wokker_ios_news_queue.staff_can_read(position_name text, fired boolean)
RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
    SELECT NOT COALESCE(fired, false)
       AND btrim(regexp_replace(translate(translate(COALESCE(position_name,''),
           U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000',
           repeat(' ',28)),
           'ТАЙНЫЙГОСТЬ', 'тайныйгость'), ' +', ' ', 'g')) <> 'тайный гость'
$$;
REVOKE ALL ON FUNCTION wokker_ios_news_queue.staff_can_read(text, boolean) FROM PUBLIC;

-- Returns a page of opaque work coordinates only. The caller advances a keyset
-- cursor after a denied candidate, then starts over on a later pass.
CREATE FUNCTION wokker_ios_news_queue.candidates(after_news integer, after_user bigint)
RETURNS TABLE(news_id integer, user_id bigint)
LANGUAGE sql SECURITY DEFINER STABLE SET search_path = pg_catalog, pg_temp AS $$
    SELECT DISTINCT q.news_id, w.user_id
    FROM wokker_ios_news_queue.current_publications q
    JOIN wokker_ios_news_queue.publications p USING(news_id)
    JOIN wokker_ios_news.subscriptions s ON s.consented_at <= q.queued_at
        AND pg_visible_in_snapshot(s.consent_xid, p.capture_snapshot)
    JOIN public.web_sessions w ON w.token = s.session_key
        AND w.last_used_at >= statement_timestamp() - interval '30 days'
    JOIN public.users u ON u.user_id = w.user_id
        AND wokker_ios_news_queue.staff_can_read(u.position, u.is_fired)
    WHERE (q.news_id, w.user_id) > (after_news, after_user)
      AND NOT EXISTS (SELECT FROM wokker_ios_news_queue.attempts t
                      WHERE t.news_id = q.news_id AND t.user_id = w.user_id)
    ORDER BY q.news_id, w.user_id LIMIT 64
$$;
REVOKE ALL ON FUNCTION wokker_ios_news_queue.candidates(integer,bigint) FROM PUBLIC;

CREATE FUNCTION wokker_ios_news_queue.claim_news(p_news integer, p_user bigint)
RETURNS TABLE(endpoint text, p256dh text, auth text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    source record;
    gate wokker_ios_news_queue.activation%ROWTYPE;
    note wokker_ios_news_queue.publications%ROWTYPE;
    account record;
    session_row record;
    sub record;
    token_candidate text;
    observed timestamptz;
BEGIN
    -- Lock order follows publication/cancellation and mobile session revocation.
    SELECT n.status, n.restaurant_key INTO source FROM public.news n WHERE n.id = p_news FOR SHARE;
    IF NOT FOUND OR source.status IS DISTINCT FROM 'published' OR NULLIF(source.restaurant_key,'') IS NOT NULL
       THEN RETURN; END IF;
    SELECT * INTO gate FROM wokker_ios_news_queue.activation WHERE singleton FOR SHARE;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT * INTO note FROM wokker_ios_news_queue.publications p WHERE p.news_id=p_news FOR SHARE;
    IF NOT FOUND OR note.cancelled_at IS NOT NULL OR note.activation_id <> gate.generation
        OR note.activation_start <> gate.starts_at OR note.capture_snapshot IS NULL
        THEN RETURN; END IF;
    SELECT u.position, u.is_fired INTO account FROM public.users u WHERE u.user_id=p_user FOR SHARE;
    IF NOT FOUND OR NOT wokker_ios_news_queue.staff_can_read(account.position, account.is_fired)
        THEN RETURN; END IF;
    -- The mobile consent route issues only portal-cookie subscriptions. Require
    -- one linked live session; now select and lock it again before taking keys.
    SELECT w.token INTO token_candidate FROM public.web_sessions w
        JOIN wokker_ios_news.subscriptions s ON s.session_key=w.token
        WHERE w.user_id=p_user AND s.consented_at <= note.queued_at
          AND pg_visible_in_snapshot(s.consent_xid, note.capture_snapshot)
          AND w.last_used_at >= clock_timestamp() - interval '30 days'
        ORDER BY s.consented_at DESC, w.token LIMIT 1;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT w.last_used_at INTO session_row FROM public.web_sessions w
        WHERE w.token=token_candidate AND w.user_id=p_user FOR SHARE;
    IF NOT FOUND THEN RETURN; END IF;
    SELECT s.endpoint, s.p256dh, s.auth, s.consented_at, s.consent_xid INTO sub FROM wokker_ios_news.subscriptions s
        WHERE s.session_key=token_candidate FOR SHARE;
    IF NOT FOUND THEN RETURN; END IF;
    observed := clock_timestamp();
    IF observed < gate.starts_at OR observed >= gate.ends_at
       OR observed >= note.queued_at + interval '15 minutes'
       OR session_row.last_used_at < observed - interval '30 days'
       OR sub.consented_at > note.queued_at OR sub.consent_xid IS NULL
       OR NOT pg_visible_in_snapshot(sub.consent_xid, note.capture_snapshot)
       THEN RETURN; END IF;

    INSERT INTO wokker_ios_news_queue.attempts(news_id,user_id)
        VALUES (p_news,p_user) ON CONFLICT DO NOTHING;
    IF NOT FOUND THEN RETURN; END IF;
    RETURN QUERY SELECT sub.endpoint, sub.p256dh, sub.auth;
END $$;
REVOKE ALL ON FUNCTION wokker_ios_news_queue.claim_news(integer,bigint) FROM PUBLIC;
COMMIT;
