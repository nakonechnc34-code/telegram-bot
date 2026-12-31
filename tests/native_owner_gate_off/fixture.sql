-- Synthetic PG17 only. Exact protected local identity, no application data.
DO $$ BEGIN
 IF current_user<>'fixture_admin' OR current_database()<>'postgres'
 OR current_setting('port')<>'55432' OR inet_server_addr() IS NOT NULL
 OR current_setting('data_directory')<>'/mnt/wokker-db-secure/data'
 THEN RAISE EXCEPTION 'fixture-only'; END IF;
END $$;
CREATE SCHEMA wokker_push_policy;
CREATE SCHEMA wokker_push_runtime;
CREATE SCHEMA wokker_stoplists_plan;
CREATE SCHEMA wokker_vendor_reviews;
CREATE SCHEMA wokker_yandex_acl;
CREATE SCHEMA wokker_yandex_collector;
CREATE SCHEMA wokker_yandex_health;
CREATE SCHEMA wokker_yandex_ratings;
CREATE TABLE public.users(user_id bigint PRIMARY KEY, login text, position text,
 is_super_admin bool,is_admin bool,is_fired bool,is_blocked bool,permissions jsonb,
 restaurant_key text,additional_restaurant_keys text[],office_employee bool,password_hash text);
CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL,last_used_at timestamptz);
INSERT INTO public.users(user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked)
 VALUES(99,'owner99','Owner',true,true,false,false),(98,'other98','Owner',true,true,false,false);
INSERT INTO public.web_sessions VALUES ('synthetic-old',99,NULL);
CREATE FUNCTION public.fixture_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
END $$;
CREATE TRIGGER fixture_guard1 BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION public.fixture_guard();
CREATE TRIGGER fixture_guard2 AFTER UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION public.fixture_guard();
CREATE TRIGGER fixture_guard3 BEFORE DELETE ON public.users FOR EACH ROW EXECUTE FUNCTION public.fixture_guard();
DO $$ BEGIN
 FOR n IN 1..15 LOOP
 EXECUTE format('CREATE FUNCTION public.fixture_func%s() RETURNS int LANGUAGE sql IMMUTABLE AS %L',n,'SELECT 1');
 END LOOP;
END $$;
