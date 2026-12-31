CREATE TABLE public.users (user_id bigint PRIMARY KEY, hidden text);
INSERT INTO public.users VALUES (1,'synthetic-only');
CREATE TABLE public.restaurants(key text PRIMARY KEY, name text NOT NULL, force_status text, territory_manager_id bigint REFERENCES public.users(user_id));
CREATE TABLE public.sales_imports(id serial PRIMARY KEY,restaurant_key text NOT NULL REFERENCES public.restaurants(key),status text,rows_count int,processed_at timestamptz,hidden text);
CREATE TABLE public.sales_records(id serial PRIMARY KEY, import_id int REFERENCES public.sales_imports(id), restaurant_key text,sale_date date,total_amount numeric,payment_method text,extra_data jsonb,employee_name text);
CREATE TABLE public.sales_iiko_snapshots(restaurant_key text,sale_date date,import_id int REFERENCES public.sales_imports(id),fingerprint text,observed_at timestamptz,PRIMARY KEY(restaurant_key,sale_date));
CREATE FUNCTION public.unneeded() RETURNS integer LANGUAGE sql AS $$ SELECT 1 $$;
INSERT INTO public.restaurants VALUES ('тест-А','Тестовая точка','open',NULL),('other','Other','open',NULL);
INSERT INTO public.sales_imports(restaurant_key,status,rows_count,processed_at,hidden) VALUES
 ('тест-А','completed',2,'2001-01-02 00:01:00+03','synthetic'),
 ('other','completed',1,'2001-01-02 00:30:00+03','synthetic');
INSERT INTO public.sales_records(import_id,restaurant_key,sale_date,total_amount,payment_method,extra_data,employee_name) VALUES
 (1,'тест-А','2001-01-01',120.25,'cash','{"opening_hour":12}','synthetic'),
 (1,'тест-А','2001-01-01',-20.15,NULL,'{"opening_hour":"13"}','synthetic'),
 (2,'other','2001-01-01',999,'cash','{"opening_hour":12}','synthetic');
INSERT INTO public.sales_iiko_snapshots VALUES ('тест-А','2001-01-01',1,repeat('a',64),'2001-01-02 00:02:00+03');
