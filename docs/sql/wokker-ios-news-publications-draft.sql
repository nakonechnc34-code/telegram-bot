-- Manual review only. No settings rows, subscriber access, or delivery code.
BEGIN;
CREATE SCHEMA wokker_ios_news_queue;
REVOKE ALL ON SCHEMA wokker_ios_news_queue FROM PUBLIC;

CREATE TABLE wokker_ios_news_queue.activation (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    generation bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL,
    CHECK (ends_at > starts_at AND ends_at <= starts_at + interval '7 days')
);
CREATE TABLE wokker_ios_news_queue.publications (
    news_id integer PRIMARY KEY REFERENCES public.news(id) ON DELETE CASCADE,
    activation_id bigint NOT NULL,
    activation_start timestamptz NOT NULL,
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    cancelled_at timestamptz NULL
);
ALTER TABLE wokker_ios_news_queue.activation ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_ios_news_queue.publications ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_ios_news_queue FROM PUBLIC;

CREATE FUNCTION wokker_ios_news_queue.capture_publication()
RETURNS trigger LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $body$
DECLARE
    is_final_global boolean;
    already_published boolean;
    rollout_id bigint;
    cutoff timestamptz;
    stop_at timestamptz;
    observed_at timestamptz;
BEGIN
    IF TG_RELID <> 'public.news'::regclass THEN
        RAISE EXCEPTION 'unexpected source';
    END IF;
    -- The application may change status and restaurant in separate statements.
    -- In the deferred trigger, use the transaction's final source row.
    SELECT (n.status = 'published' AND NULLIF(n.restaurant_key, '') IS NULL)
        INTO is_final_global
        FROM public.news AS n WHERE n.id = NEW.id;
    IF is_final_global IS DISTINCT FROM true THEN
        UPDATE wokker_ios_news_queue.publications SET cancelled_at = clock_timestamp()
            WHERE news_id = NEW.id AND cancelled_at IS NULL;
        RETURN NULL;
    END IF;
    IF NEW.status IS DISTINCT FROM 'published' THEN
        RETURN NULL;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        already_published := OLD.status = 'published';
        IF already_published IS DISTINCT FROM false THEN
            RETURN NULL;
        END IF;
    END IF;

    SELECT generation, starts_at, ends_at INTO rollout_id, cutoff, stop_at
        FROM wokker_ios_news_queue.activation WHERE singleton FOR SHARE;
    observed_at := clock_timestamp();
    IF cutoff IS NULL OR observed_at < cutoff OR observed_at >= stop_at THEN
        RETURN NULL;
    END IF;
    -- Retain the tombstone on unpublish. Republishing the same ID cannot notify twice.
    INSERT INTO wokker_ios_news_queue.publications(news_id, activation_id, activation_start, queued_at)
        VALUES (NEW.id, rollout_id, cutoff, observed_at) ON CONFLICT(news_id) DO NOTHING;
    RETURN NULL;
END;
$body$;
REVOKE ALL ON FUNCTION wokker_ios_news_queue.capture_publication() FROM PUBLIC;

CREATE CONSTRAINT TRIGGER wokker_ios_news_capture
    AFTER INSERT OR UPDATE OF status, restaurant_key ON public.news
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    EXECUTE FUNCTION wokker_ios_news_queue.capture_publication();

-- Preparation only: no grants. A future sender must still lock and recheck
-- source, activation, subscriber, consent, and session before setting a fence.
CREATE VIEW wokker_ios_news_queue.current_publications WITH (security_barrier = true) AS
    SELECT p.news_id, p.queued_at, p.activation_start
    FROM wokker_ios_news_queue.publications AS p
    JOIN public.news AS n ON n.id = p.news_id
    JOIN wokker_ios_news_queue.activation AS a ON a.singleton AND a.generation = p.activation_id
       AND a.starts_at = p.activation_start
    WHERE p.cancelled_at IS NULL AND n.status = 'published'
      AND NULLIF(n.restaurant_key, '') IS NULL
      AND clock_timestamp() >= a.starts_at AND clock_timestamp() < a.ends_at
      AND clock_timestamp() < p.queued_at + interval '15 minutes';
REVOKE ALL ON wokker_ios_news_queue.current_publications FROM PUBLIC;
COMMIT;
