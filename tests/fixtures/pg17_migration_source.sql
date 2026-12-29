-- SYNTHETIC CI fixture only, never source/target production.
SET ROLE wokker_app_owner;
ALTER SCHEMA public OWNER TO wokker_app_owner;
CREATE TABLE public.fixture_orders(id bigserial PRIMARY KEY, label text NOT NULL UNIQUE, restaurant_id integer NOT NULL);
CREATE TABLE public.fixture_accounts(id bigint PRIMARY KEY, visible boolean NOT NULL, private_note text NOT NULL);
INSERT INTO public.fixture_orders(label,restaurant_id) VALUES('Москва-Сити',1),('Океания',2);
INSERT INTO public.fixture_accounts VALUES(1,true,'synthetic private note'),(2,false,'synthetic other note');
CREATE FUNCTION public.fixture_label(v text) RETURNS text LANGUAGE sql IMMUTABLE AS 'SELECT lower(v)';
-- Deliberate cloud-like ACL/default grants to normalize away.
GRANT USAGE ON SCHEMA public TO anon,authenticated,service_role;
GRANT ALL ON public.fixture_orders,public.fixture_accounts TO anon,authenticated,service_role;
GRANT ALL ON SEQUENCE public.fixture_orders_id_seq TO anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.fixture_label(text) TO anon,authenticated,service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon,authenticated,service_role;
GRANT USAGE ON SCHEMA public TO wokker_push_news_definer,wokker_yandex_verifier;
GRANT SELECT(id,visible) ON public.fixture_accounts TO wokker_push_news_definer,wokker_yandex_verifier;
CREATE SCHEMA wokker_push_policy AUTHORIZATION wokker_app_owner;
CREATE SCHEMA wokker_push_runtime AUTHORIZATION wokker_app_owner;
CREATE TABLE wokker_push_policy.fixture_policy(id bigint PRIMARY KEY);
CREATE TABLE wokker_push_runtime.fixture_news_claim(id bigint PRIMARY KEY, state text NOT NULL);
INSERT INTO wokker_push_policy.fixture_policy VALUES(1);
INSERT INTO wokker_push_runtime.fixture_news_claim VALUES(1,'uncertain');
ALTER TABLE wokker_push_policy.fixture_policy ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_push_runtime.fixture_news_claim ENABLE ROW LEVEL SECURITY;
GRANT USAGE ON SCHEMA wokker_push_runtime TO wokker_push_news_definer,wokker_push_news_sender;
GRANT SELECT(id,state),UPDATE(state) ON wokker_push_runtime.fixture_news_claim TO wokker_push_news_definer;
RESET ROLE;
CREATE FUNCTION wokker_push_runtime.fixture_news_state() RETURNS text
 LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS
 'SELECT state FROM wokker_push_runtime.fixture_news_claim WHERE id=1';
ALTER FUNCTION wokker_push_runtime.fixture_news_state() OWNER TO wokker_push_news_definer;
REVOKE ALL ON FUNCTION wokker_push_runtime.fixture_news_state() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION wokker_push_runtime.fixture_news_state() TO wokker_push_news_sender;

SET ROLE wokker_stoplist_plan_owner;
CREATE SCHEMA wokker_stoplists_plan AUTHORIZATION wokker_stoplist_plan_owner;
CREATE TABLE wokker_stoplists_plan.plan_drafts(id uuid PRIMARY KEY,owner_user_id bigint NOT NULL,revision integer NOT NULL,plan jsonb NOT NULL);
ALTER TABLE wokker_stoplists_plan.plan_drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_stoplists_plan.plan_drafts FORCE ROW LEVEL SECURITY;
CREATE POLICY plan_select_actor ON wokker_stoplists_plan.plan_drafts FOR SELECT TO wokker_stoplist_plan_writer
 USING(owner_user_id=NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint);
CREATE POLICY plan_insert_actor ON wokker_stoplists_plan.plan_drafts FOR INSERT TO wokker_stoplist_plan_writer
 WITH CHECK(owner_user_id=NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint);
CREATE POLICY plan_update_actor ON wokker_stoplists_plan.plan_drafts FOR UPDATE TO wokker_stoplist_plan_writer
 USING(owner_user_id=NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint)
 WITH CHECK(owner_user_id=NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint);
GRANT USAGE ON SCHEMA wokker_stoplists_plan TO wokker_stoplist_plan_writer;
GRANT SELECT ON wokker_stoplists_plan.plan_drafts TO wokker_stoplist_plan_writer;
GRANT INSERT(id,owner_user_id,revision,plan),UPDATE(revision,plan) ON wokker_stoplists_plan.plan_drafts TO wokker_stoplist_plan_writer;
RESET ROLE;
INSERT INTO wokker_stoplists_plan.plan_drafts VALUES('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',91,3,'{"fixture":true}'),('bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',92,1,'{}');

SET ROLE wokker_yandex_storage;
CREATE SCHEMA wokker_vendor_reviews AUTHORIZATION wokker_yandex_storage;
CREATE SCHEMA wokker_yandex_collector AUTHORIZATION wokker_yandex_storage;
CREATE SCHEMA wokker_yandex_health AUTHORIZATION wokker_yandex_storage;
CREATE SCHEMA wokker_yandex_ratings AUTHORIZATION wokker_yandex_storage;
CREATE TABLE wokker_vendor_reviews.fixture_review(id bigint PRIMARY KEY,label text NOT NULL UNIQUE,state text NOT NULL);
CREATE TABLE wokker_yandex_collector.fixture_cursor(id bigserial PRIMARY KEY,source_revision bigint NOT NULL);
CREATE TABLE wokker_yandex_health.fixture_health(id bigint PRIMARY KEY,ok boolean NOT NULL);
CREATE TABLE wokker_yandex_ratings.fixture_rating(id bigint PRIMARY KEY,score integer NOT NULL);
DO $$
DECLARE n text; t text;
BEGIN
  FOR n,t IN SELECT * FROM (VALUES
   ('wokker_vendor_reviews','fixture_review'),('wokker_yandex_collector','fixture_cursor'),
   ('wokker_yandex_health','fixture_health'),('wokker_yandex_ratings','fixture_rating')) s(n,t) LOOP
    EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY',n,t);
    EXECUTE format('ALTER TABLE %I.%I FORCE ROW LEVEL SECURITY',n,t);
    EXECUTE format('CREATE POLICY fixture_runtime ON %I.%I TO wokker_yandex_runtime USING(true) WITH CHECK(true)',n,t);
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO wokker_yandex_runtime',n);
    EXECUTE format('GRANT SELECT,INSERT ON %I.%I TO wokker_yandex_runtime',n,t);
  END LOOP;
END $$;
GRANT UPDATE(state) ON wokker_vendor_reviews.fixture_review TO wokker_yandex_runtime;
GRANT USAGE ON SEQUENCE wokker_yandex_collector.fixture_cursor_id_seq TO wokker_yandex_runtime;
ALTER DEFAULT PRIVILEGES IN SCHEMA wokker_vendor_reviews GRANT SELECT ON TABLES TO wokker_yandex_runtime;
RESET ROLE;
INSERT INTO wokker_vendor_reviews.fixture_review VALUES(1,'synthetic terminal','confirmed'),(2,'synthetic unknown','uncertain');
INSERT INTO wokker_yandex_collector.fixture_cursor(source_revision) VALUES(5),(9);
INSERT INTO wokker_yandex_health.fixture_health VALUES(1,true);
INSERT INTO wokker_yandex_ratings.fixture_rating VALUES(1,5);
SET ROLE wokker_yandex_verifier;
CREATE SCHEMA wokker_yandex_acl AUTHORIZATION wokker_yandex_verifier;
CREATE FUNCTION wokker_yandex_acl.fixture_verify(v bigint) RETURNS boolean
 LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS 'SELECT visible FROM public.fixture_accounts WHERE id=v';
REVOKE ALL ON FUNCTION wokker_yandex_acl.fixture_verify(bigint) FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_yandex_acl TO wokker_yandex_runtime;
GRANT EXECUTE ON FUNCTION wokker_yandex_acl.fixture_verify(bigint) TO wokker_yandex_runtime;
RESET ROLE;
-- Intentional managed schemas exist but are not part of restore closure.
CREATE SCHEMA auth; CREATE TABLE auth.fixture_user(id bigint PRIMARY KEY);
INSERT INTO auth.fixture_user VALUES(711);
CREATE SCHEMA storage; CREATE TABLE storage.fixture_file(id bigint);
CREATE SCHEMA vault; CREATE TABLE vault.fixture_secret(id bigint);
