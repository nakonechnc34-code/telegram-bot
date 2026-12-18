CREATE ROLE installer NOLOGIN CREATEROLE NOSUPERUSER;
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN;
CREATE DATABASE wokker_install OWNER installer;
\connect wokker_install
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO installer;
SET ROLE installer;
CREATE TABLE public.users(user_id bigint PRIMARY KEY, login text, position text, is_fired bool);
CREATE TABLE public.web_sessions(token text PRIMARY KEY, user_id bigint, last_used_at timestamptz);
CREATE TABLE public.news(id bigint PRIMARY KEY,status text,restaurant_key text);
INSERT INTO public.news VALUES (1,'published',NULL);
ALTER DEFAULT PRIVILEGES GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES GRANT EXECUTE ON FUNCTIONS TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES GRANT USAGE, CREATE ON SCHEMAS TO anon, authenticated, service_role;
\ir ../../docs/sql/wokker-install-news-push-off.sql
RESET ROLE;
DO $checks$
DECLARE r text;
BEGIN
 FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
   IF has_schema_privilege(r,'wokker_push_runtime','USAGE')
      OR has_function_privilege(r,'wokker_push_runtime.take_news()','EXECUTE')
      OR has_table_privilege(r,'public.wokker_native_push_devices','SELECT')
      OR has_table_privilege(r,'public.wokker_notification_outbox','INSERT')
      OR has_sequence_privilege(r,'public.wokker_notification_outbox_id_seq','USAGE') THEN
     RAISE EXCEPTION 'Unexpected API permission: %', r;
   END IF;
 END LOOP;
 IF (SELECT count(*) FROM public.news) <> 1
    OR EXISTS (SELECT FROM public.wokker_notification_outbox)
    OR EXISTS (SELECT FROM wokker_push_runtime.news_settings)
    OR NOT has_function_privilege('wokker_push_news_sender','wokker_push_runtime.take_news()','EXECUTE')
    OR EXISTS (SELECT FROM pg_roles WHERE rolcanlogin AND rolname IN
        ('wokker_push_news_sender','wokker_push_news_definer')) THEN
   RAISE EXCEPTION 'Installation was not isolated and off';
 END IF;
END
$checks$;
SET ROLE wokker_push_news_sender;
DO $off$
BEGIN
 IF EXISTS (SELECT FROM wokker_push_runtime.take_news()) THEN
   RAISE EXCEPTION 'Disabled function unexpectedly reserved a delivery';
 END IF;
END
$off$;
RESET ROLE;
