\set ON_ERROR_STOP on
DO $$ BEGIN
 IF current_database() <> 'wokker_ios_pilot' OR inet_server_addr() <> '127.0.0.1'::inet THEN
     RAISE EXCEPTION 'disposable local database required';
 END IF;
END $$;
CREATE TABLE users(user_id bigint PRIMARY KEY, position text, is_fired boolean DEFAULT false);
CREATE TABLE web_sessions(token text PRIMARY KEY, user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
 last_used_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE news(id serial PRIMARY KEY,title text,restaurant_key text,status text NOT NULL);
\ir ../../docs/sql/wokker-ios-news-subscription-draft.sql
\ir ../../docs/sql/wokker-ios-news-publications-draft.sql
\ir ../../docs/sql/wokker-ios-news-claim-draft.sql
\ir ../../docs/sql/wokker-ios-news-pilot-draft.sql
INSERT INTO users VALUES (1,'Сотрудник',false),(2,'Сотрудник',false);
INSERT INTO web_sessions(token,user_id) VALUES('fixture1',1),('fixture2',2);
INSERT INTO wokker_ios_news.subscriptions(session_key,endpoint,p256dh,auth)
VALUES ('fixture1','https://fixture.push.apple.com/pilot1',repeat('A',87),repeat('B',22)),
       ('fixture2','https://fixture.push.apple.com/pilot2',repeat('C',87),repeat('D',22));
INSERT INTO wokker_ios_news_queue.activation(starts_at,ends_at)
VALUES(clock_timestamp()-interval '1 minute',clock_timestamp()+interval '10 minutes');
INSERT INTO news(id,title,status) VALUES (10,'fixture','published'),(20,'other','published');
CREATE ROLE fixture_pilot_sender;
GRANT USAGE ON SCHEMA wokker_ios_news_queue TO fixture_pilot_sender;
GRANT EXECUTE ON FUNCTION wokker_ios_news_queue.claim_pilot() TO fixture_pilot_sender;
SET ROLE fixture_pilot_sender;
DO $$ BEGIN
 IF EXISTS (SELECT FROM wokker_ios_news_queue.claim_pilot()) THEN RAISE EXCEPTION 'unconfigured'; END IF;
 BEGIN
    PERFORM 1 FROM wokker_ios_news_queue.claim_news(20,2);
    RAISE EXCEPTION 'unscoped claim permitted';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
INSERT INTO wokker_ios_news_queue.pilot(news_id,user_id,expires_at) VALUES(10,1,now()+interval '5 minutes');
SET ROLE fixture_pilot_sender;
DO $$ BEGIN IF EXISTS (SELECT FROM wokker_ios_news_queue.claim_pilot()) THEN RAISE EXCEPTION 'more than one device'; END IF; END $$;
RESET ROLE;
DO $$ BEGIN IF EXISTS (SELECT FROM wokker_ios_news_queue.attempts) THEN RAISE EXCEPTION 'fence leaked'; END IF; END $$;
DELETE FROM wokker_ios_news.subscriptions WHERE session_key='fixture2';
UPDATE wokker_ios_news_queue.pilot SET expires_at=now()-interval '1 minute';
DO $$ BEGIN IF EXISTS (SELECT FROM wokker_ios_news_queue.claim_pilot()) THEN RAISE EXCEPTION 'expired'; END IF; END $$;
UPDATE wokker_ios_news_queue.pilot SET expires_at=now()+interval '5 minutes';
SET ROLE fixture_pilot_sender;
DO $$ BEGIN
 IF (SELECT count(*) FROM wokker_ios_news_queue.claim_pilot() WHERE endpoint ='https://fixture.push.apple.com/pilot1') <> 1
     THEN RAISE EXCEPTION 'expected one target'; END IF;
 IF EXISTS (SELECT FROM wokker_ios_news_queue.claim_pilot()) THEN RAISE EXCEPTION 'pilot repeated'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN IF (SELECT count(*) FROM wokker_ios_news_queue.attempts WHERE news_id=10 AND user_id=1) <> 1
    THEN RAISE EXCEPTION 'one scoped fence expected'; END IF; END $$;
\echo 'pilot isolation and one-time delivery gates passed'
