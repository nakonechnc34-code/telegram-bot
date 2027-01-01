-- Disposable PG17 ONLY. No import, connection string or production DDL.
\set ON_ERROR_STOP on
DO $$ BEGIN
 IF current_user<>'fixture_admin' OR current_database()<>'wk_read_test'
    OR current_setting('server_version_num')::integer/10000<>17
    OR current_setting('listen_addresses')<>'' OR inet_server_addr() IS NOT NULL
 THEN RAISE EXCEPTION 'HOLD: isolated PG17 fixture only'; END IF;
END $$;
REVOKE TEMP ON DATABASE wk_read_test FROM PUBLIC;
CREATE TABLE public.restaurants(key text PRIMARY KEY, name text NOT NULL, territory_manager_id bigint,
    force_status text, sort integer, hours text);
CREATE TABLE public.users(user_id bigint PRIMARY KEY, full_name text, position text, restaurant_key text,
    login text, password_hash text, is_fired boolean DEFAULT false, is_admin boolean DEFAULT false);
CREATE TABLE public.control_guest_identity_history(user_id bigint PRIMARY KEY);
CREATE TABLE public.timesheet_workspace_settings(singleton boolean, name text, default_month date, suggestions boolean, revision integer);
CREATE TABLE public.timesheet_rounding_settings(singleton boolean, step_minutes integer);
CREATE TABLE public.timesheet_records(user_id bigint,work_date date,hours numeric,status text,
    restaurant_key text,start_time time,end_time time,PRIMARY KEY(user_id,work_date));
CREATE TABLE public.attendance_import_days(user_id bigint,work_date date,worked_minutes integer,status text,
    restaurant_key text,PRIMARY KEY(user_id,work_date,restaurant_key));
CREATE TABLE public.timesheet_approvals(restaurant_key text,month_start date,status text,PRIMARY KEY(restaurant_key,month_start));
CREATE TABLE public.positions(id integer PRIMARY KEY,name text,is_archived boolean,sort integer);
CREATE TABLE public.schedule_restaurant_settings(restaurant_key text PRIMARY KEY, fot_percent numeric,revision integer);
CREATE TABLE public.schedule_role_rules(position_id integer PRIMARY KEY,hourly_rate numeric,
    min_shift_minutes integer,max_shift_minutes integer,minimum_present integer);
CREATE TABLE public.schedule_restaurant_hours(restaurant_key text,weekday integer,open_minute integer,close_minute integer);
CREATE TABLE public.schedule_days(restaurant_key text, work_date date,revision integer, shifts jsonb,
    PRIMARY KEY(restaurant_key,work_date));
CREATE TABLE public.sales_daily_plans(restaurant_key text,plan_date date,amount numeric);
CREATE TABLE public.sales_records(restaurant_key text,sale_date date,total_amount numeric,extra_data jsonb);
INSERT INTO restaurants VALUES ('alpha','Точка А',11,'open',1,'09:00-20:00'),
    ('beta','Точка Б',12,'open',2,'09:00-20:00'),('closed','Закрыта',11,'closed',3,NULL),('office','Офис',11,'open',4,NULL);
INSERT INTO users(user_id,full_name,position,restaurant_key,login,password_hash) VALUES
    (101,'Тестовый повар А','Повар','alpha','a101','NEVER_RETURN'),
    (102,'Тестовый повар Б','Повар','beta','b102','NEVER_RETURN'),
    (103,'HIDDEN_GUEST','Тайный гость','alpha','guest','NEVER_RETURN'),
    (104,'FORMER_GUEST','Повар','alpha','former','NEVER_RETURN'),
    (105,'RETIRED','Повар','alpha','retired','NEVER_RETURN');
UPDATE users SET is_fired=true WHERE user_id=105;
INSERT INTO control_guest_identity_history VALUES(104);
INSERT INTO timesheet_workspace_settings VALUES(true,'WOKKER · Табель 2.0',NULL,false,1);
INSERT INTO timesheet_rounding_settings VALUES(true,5);
INSERT INTO positions VALUES (1,'Повар',false,1),(2,'Тайный гость',false,2);
INSERT INTO schedule_role_rules VALUES(1,300,120,720,1);
INSERT INTO schedule_restaurant_settings VALUES ('alpha',20,1),('beta',20,1);
INSERT INTO schedule_restaurant_hours SELECT key,d,540,1200 FROM restaurants CROSS JOIN generate_series(0,6) d;
INSERT INTO timesheet_records SELECT user_id,current_date,6,'work',restaurant_key,'09:00','15:00' FROM users;
INSERT INTO attendance_import_days VALUES(101,current_date,362,'work','alpha');
INSERT INTO timesheet_approvals VALUES ('alpha',date_trunc('month',current_date),'pending');
INSERT INTO schedule_days SELECT restaurant_key,current_date,1,jsonb_build_array(jsonb_build_object(
    'employee_id',user_id,'role_id',1,'start',540,'end',930,'breaks','[[720,750]]'::jsonb))
    FROM users WHERE user_id IN (101,102);
INSERT INTO sales_daily_plans SELECT 'alpha',current_date+i,30000 FROM generate_series(-7,7) i;
INSERT INTO sales_records SELECT 'alpha',current_date-i,500,'{"opening_hour":"11","check_count":1,"private":"NEVER_RETURN"}'
    FROM generate_series(1,21) i;
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.schedule_days ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.timesheet_records ENABLE ROW LEVEL SECURITY;
-- This row otherwise matches both reader filters. A privileged view owner would leak it.
INSERT INTO public.users(user_id,full_name,position,restaurant_key,login)
VALUES(106,'RLS_CANARY','Повар','alpha','canary');
ALTER TABLE public.users FORCE ROW LEVEL SECURITY;
ALTER TABLE public.timesheet_records FORCE ROW LEVEL SECURITY;
ALTER TABLE public.schedule_days FORCE ROW LEVEL SECURITY;
CREATE POLICY fixture_visible ON public.users FOR SELECT USING (user_id<>106);
CREATE POLICY fixture_times ON public.timesheet_records FOR SELECT USING (user_id<>106);
CREATE POLICY fixture_schedule ON public.schedule_days FOR SELECT USING (restaurant_key<>'closed');
