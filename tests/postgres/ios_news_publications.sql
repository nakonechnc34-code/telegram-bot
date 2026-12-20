-- Run this fixture only in a freshly-created disposable local PostgreSQL DB.
\set ON_ERROR_STOP on
DO $$ BEGIN
    IF current_database() <> 'ios_news_queue_test' OR inet_server_addr() <> '127.0.0.1'::inet THEN
        RAISE EXCEPTION 'disposable local database required';
    END IF;
END $$;
CREATE TABLE public.news (
    id serial PRIMARY KEY, title text NOT NULL, body text, image_url text, restaurant_key text,
    status text NOT NULL DEFAULT 'pending', created_at timestamptz NOT NULL DEFAULT now(),
    publish_at timestamptz
);
INSERT INTO public.news (id,title,status) VALUES(1,'Existing','published');
\ir ../../docs/sql/wokker-ios-news-publications-draft.sql
INSERT INTO public.news (id,title,status) VALUES(2,'Off','published');
DO $$ BEGIN
    IF EXISTS (SELECT FROM wokker_ios_news_queue.publications) THEN RAISE EXCEPTION 'off or history'; END IF;
END $$;
\echo 'ok: default off and no history'

INSERT INTO wokker_ios_news_queue.activation(starts_at, ends_at)
VALUES(clock_timestamp() + interval '1 day',clock_timestamp() + interval '2 days');
INSERT INTO public.news(id,title,status) VALUES(3,'Before rollout','published');
DO $$ BEGIN
    IF EXISTS (SELECT FROM wokker_ios_news_queue.publications) THEN RAISE EXCEPTION 'future cutoff'; END IF;
END $$;
UPDATE wokker_ios_news_queue.activation SET
    starts_at=clock_timestamp() - interval '1 minute', ends_at=clock_timestamp() + interval '1 hour';
CREATE ROLE fixture_publisher;
GRANT INSERT, SELECT, UPDATE, DELETE ON public.news TO fixture_publisher;
SET ROLE fixture_publisher;
INSERT INTO public.news(id,title,status,restaurant_key) VALUES
    (4,'Global','published',NULL),(5,'Local','published','a'),(6,'Pending','pending',NULL),
    (7,'Scheduled','scheduled',NULL),(8,'Manual local','pending',NULL),(9,'Become global','pending','a'),
    (10,'Approved','pending',NULL);
UPDATE public.news SET status='published' WHERE id=7 AND status='scheduled';
UPDATE public.news SET status='published' WHERE id=10 AND status='pending';
BEGIN;
UPDATE public.news SET status='published' WHERE id IN (8,9);
UPDATE public.news SET restaurant_key='a' WHERE id=8;
UPDATE public.news SET restaurant_key=NULL WHERE id=9;
COMMIT;
DO $$ BEGIN
  BEGIN
    PERFORM 1 FROM wokker_ios_news_queue.publications;
    RAISE EXCEPTION 'publisher can read queue';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
DO $$ BEGIN
    IF (SELECT array_agg(news_id ORDER BY news_id) FROM wokker_ios_news_queue.current_publications)
        IS DISTINCT FROM ARRAY[4,7,9,10] THEN RAISE EXCEPTION 'wrong source or final scope'; END IF;
END $$;
\echo 'ok: future cutoff, auto/manual approval, and final scope without grants'

UPDATE public.news SET title='Edited', status='published' WHERE id=4;
BEGIN;
UPDATE public.news SET status='published' WHERE id=6;
ROLLBACK;
BEGIN;
INSERT INTO public.news(id,title,status) VALUES(11,'Delete before commit','published');
DELETE FROM public.news WHERE id=11;
COMMIT;
DO $$ BEGIN
    IF (SELECT count(*) FROM wokker_ios_news_queue.publications) <> 4 THEN RAISE EXCEPTION 'duplicate, deleted or rolled-back event'; END IF;
END $$;
\echo 'ok: edit is not republication; rollback and delete-before-commit are clean'

UPDATE public.news SET status='draft' WHERE id=4;
UPDATE public.news SET status='published' WHERE id=4;
UPDATE public.news SET restaurant_key='a' WHERE id=7;
UPDATE public.news SET restaurant_key=NULL WHERE id=7;
DELETE FROM public.news WHERE id=9;
DO $$ BEGIN
    IF (SELECT array_agg(news_id ORDER BY news_id) FROM wokker_ios_news_queue.current_publications)
        IS DISTINCT FROM ARRAY[10] THEN RAISE EXCEPTION 'revived event'; END IF;
    IF EXISTS (SELECT FROM wokker_ios_news_queue.publications WHERE news_id=9)
        THEN RAISE EXCEPTION 'orphaned event'; END IF;
END $$;
\echo 'ok: unpublish, changed scope and deletion cannot revive a notification'
UPDATE wokker_ios_news_queue.publications SET queued_at=clock_timestamp()-interval '16 minutes' WHERE news_id=10;
DO $$ BEGIN
    IF EXISTS (SELECT FROM wokker_ios_news_queue.current_publications) THEN RAISE EXCEPTION 'expired event'; END IF;
END $$;
UPDATE wokker_ios_news_queue.publications SET queued_at=clock_timestamp() WHERE news_id=10;
UPDATE wokker_ios_news_queue.activation SET starts_at=clock_timestamp()-interval '2 minutes';
DO $$ BEGIN
    IF EXISTS (SELECT FROM wokker_ios_news_queue.current_publications) THEN RAISE EXCEPTION 'old activation generation'; END IF;
END $$;
CREATE TEMP TABLE saved_gate AS SELECT starts_at, ends_at FROM wokker_ios_news_queue.activation;
DELETE FROM wokker_ios_news_queue.activation;
INSERT INTO wokker_ios_news_queue.activation(starts_at, ends_at)
SELECT starts_at, ends_at FROM saved_gate;
DO $$ BEGIN
    IF EXISTS (SELECT FROM wokker_ios_news_queue.current_publications) THEN RAISE EXCEPTION 'reused activation timestamps'; END IF;
END $$;
DELETE FROM wokker_ios_news_queue.activation;
INSERT INTO public.news(id,title,status) VALUES(12,'Off again','published');
DO $$ BEGIN
    IF EXISTS (SELECT FROM wokker_ios_news_queue.publications WHERE news_id=12) THEN RAISE EXCEPTION 'activation removal'; END IF;
END $$;
\echo 'ok: TTL, new activation does not revive prior events, and off switch'
