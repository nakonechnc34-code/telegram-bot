-- OFF rehearsal for a clean PG17 clone only. Unknown existing objects abort atomically.
\set ON_ERROR_STOP on
DO $$ BEGIN
 IF current_user<>'fixture_admin' OR current_database()<>'wk_read_test'
    OR current_setting('server_version_num')::integer/10000<>17
    OR current_setting('listen_addresses')<>'' OR inet_server_addr() IS NOT NULL
 THEN RAISE EXCEPTION 'HOLD: isolated PG17 fixture only'; END IF;
END $$;
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='3s';
CREATE ROLE wk_times_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE wk_shifts_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE wk_times_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO wk_times_owner;
GRANT SELECT(key,name,territory_manager_id,force_status) ON public.restaurants TO wk_times_owner;
GRANT SELECT(user_id,restaurant_key,full_name,position,is_fired,is_admin,login) ON public.users TO wk_times_owner;
GRANT SELECT(user_id) ON public.control_guest_identity_history TO wk_times_owner;
GRANT SELECT(singleton,name,default_month,suggestions,revision) ON public.timesheet_workspace_settings TO wk_times_owner;
GRANT SELECT(singleton,step_minutes) ON public.timesheet_rounding_settings TO wk_times_owner;
GRANT SELECT(user_id,work_date,hours,status,restaurant_key,start_time,end_time) ON public.timesheet_records TO wk_times_owner;
GRANT SELECT(user_id,work_date,worked_minutes,status,restaurant_key) ON public.attendance_import_days TO wk_times_owner;
GRANT SELECT(restaurant_key,month_start,status) ON public.timesheet_approvals TO wk_times_owner;
CREATE SCHEMA wk_times AUTHORIZATION wk_times_owner;
SET LOCAL ROLE wk_times_owner;
REVOKE ALL ON SCHEMA wk_times FROM PUBLIC;
CREATE VIEW wk_times.restaurants WITH (security_barrier=true) AS
 SELECT r.key,r.name,r.territory_manager_id
 FROM public.restaurants r
 WHERE nullif(current_setting('wk.points',true),'')::jsonb ? r.key
   AND lower(btrim(coalesce(r.force_status,'open'))) IN ('','open')
   AND lower(btrim(r.key)) NOT IN ('','office','офис')
   AND lower(btrim(r.name)) NOT IN ('','office','офис');
CREATE VIEW wk_times.users WITH (security_barrier=true) AS
 SELECT u.user_id,u.restaurant_key,u.full_name,u.position
 FROM public.users u JOIN wk_times.restaurants r ON u.restaurant_key=r.key
 WHERE NOT coalesce(u.is_fired,false) AND NOT coalesce(u.is_admin,false) AND u.login IS NOT NULL
   AND lower(btrim(regexp_replace(u.position,'[[:space:]]+',' ','g'))) <> 'тайный гость'
   AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id);

CREATE VIEW wk_times.workspace WITH (security_barrier=true) AS
 SELECT name,default_month,suggestions,revision FROM public.timesheet_workspace_settings WHERE singleton;
CREATE VIEW wk_times.rounding WITH (security_barrier=true) AS
 SELECT step_minutes FROM public.timesheet_rounding_settings WHERE singleton;
CREATE VIEW wk_times.records WITH (security_barrier=true) AS
 SELECT t.user_id,t.work_date,t.hours,t.status,coalesce(t.restaurant_key,u.restaurant_key) AS restaurant_key,
        t.start_time,t.end_time,
        EXISTS(SELECT FROM public.attendance_import_days x WHERE x.user_id=t.user_id AND x.work_date=t.work_date
          AND NOT EXISTS(SELECT FROM wk_times.restaurants s WHERE s.key=x.restaurant_key)) AS incomplete
 FROM public.timesheet_records t JOIN wk_times.users u USING(user_id)
 JOIN wk_times.restaurants r ON r.key=coalesce(t.restaurant_key,u.restaurant_key);
CREATE VIEW wk_times.imports WITH (security_barrier=true) AS
 SELECT d.user_id,d.work_date,d.worked_minutes,d.status,d.restaurant_key,
        EXISTS(SELECT FROM public.attendance_import_days x WHERE x.user_id=d.user_id AND x.work_date=d.work_date
          AND NOT EXISTS(SELECT FROM wk_times.restaurants s WHERE s.key=x.restaurant_key)) AS incomplete
 FROM public.attendance_import_days d JOIN wk_times.users u USING(user_id)
 JOIN wk_times.restaurants r ON r.key=d.restaurant_key;
CREATE VIEW wk_times.approvals WITH (security_barrier=true) AS
 SELECT a.restaurant_key,a.month_start,a.status FROM public.timesheet_approvals a
 JOIN wk_times.restaurants r ON r.key=a.restaurant_key;
REVOKE ALL ON ALL TABLES IN SCHEMA wk_times FROM PUBLIC;
GRANT USAGE ON SCHEMA wk_times TO wk_times_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA wk_times TO wk_times_reader;
RESET ROLE;

CREATE ROLE wk_shifts_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA public TO wk_shifts_owner;
GRANT SELECT(key,name,territory_manager_id,force_status,sort,hours) ON public.restaurants TO wk_shifts_owner;
GRANT SELECT(user_id,restaurant_key,full_name,position,is_fired) ON public.users TO wk_shifts_owner;
GRANT SELECT(user_id) ON public.control_guest_identity_history TO wk_shifts_owner;
GRANT SELECT(id,name,is_archived,sort) ON public.positions TO wk_shifts_owner;
GRANT SELECT(position_id,hourly_rate,min_shift_minutes,max_shift_minutes,minimum_present) ON public.schedule_role_rules TO wk_shifts_owner;
GRANT SELECT(restaurant_key,fot_percent,revision) ON public.schedule_restaurant_settings TO wk_shifts_owner;
GRANT SELECT(restaurant_key,weekday,open_minute,close_minute) ON public.schedule_restaurant_hours TO wk_shifts_owner;
GRANT SELECT(restaurant_key,work_date,revision,shifts) ON public.schedule_days TO wk_shifts_owner;
GRANT SELECT(restaurant_key,plan_date,amount) ON public.sales_daily_plans TO wk_shifts_owner;
GRANT SELECT(restaurant_key,sale_date,total_amount,extra_data) ON public.sales_records TO wk_shifts_owner;
CREATE SCHEMA wk_shifts AUTHORIZATION wk_shifts_owner;
SET LOCAL ROLE wk_shifts_owner;
REVOKE ALL ON SCHEMA wk_shifts FROM PUBLIC;
CREATE VIEW wk_shifts.restaurants WITH (security_barrier=true) AS
 SELECT r.key,r.name,r.territory_manager_id,r.sort,r.hours,r.force_status
 FROM public.restaurants r
 WHERE nullif(current_setting('wk.points',true),'')::jsonb ? r.key
   AND lower(btrim(coalesce(r.force_status,'open'))) IN ('','open')
   AND lower(btrim(r.key)) NOT IN ('','office','офис')
   AND lower(btrim(r.name)) NOT IN ('','office','офис');
CREATE VIEW wk_shifts.users WITH (security_barrier=true) AS
 SELECT u.user_id,u.restaurant_key,u.full_name,u.position,u.is_fired
 FROM public.users u JOIN wk_shifts.restaurants r ON u.restaurant_key=r.key
 WHERE NOT coalesce(u.is_fired,false)
   AND lower(btrim(regexp_replace(u.position,'[[:space:]]+',' ','g'))) <> 'тайный гость'
   AND NOT EXISTS (SELECT FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id);

CREATE VIEW wk_shifts.positions WITH (security_barrier=true) AS
 SELECT id,name,is_archived,sort FROM public.positions
 WHERE NOT coalesce(is_archived,false) AND lower(btrim(regexp_replace(name,'[[:space:]]+',' ','g'))) <> 'тайный гость';
CREATE VIEW wk_shifts.schedule_role_rules WITH (security_barrier=true) AS
 SELECT v.position_id,v.hourly_rate,v.min_shift_minutes,v.max_shift_minutes,v.minimum_present
 FROM public.schedule_role_rules v JOIN wk_shifts.positions p ON p.id=v.position_id;
CREATE VIEW wk_shifts.schedule_restaurant_settings WITH (security_barrier=true) AS
 SELECT s.restaurant_key,s.fot_percent,s.revision FROM public.schedule_restaurant_settings s
 JOIN wk_shifts.restaurants r ON r.key=s.restaurant_key;
CREATE VIEW wk_shifts.schedule_restaurant_hours WITH (security_barrier=true) AS
 SELECT h.restaurant_key,h.weekday,h.open_minute,h.close_minute FROM public.schedule_restaurant_hours h
 JOIN wk_shifts.restaurants r ON r.key=h.restaurant_key;
-- Never return raw shifts or let a filtered-out assignment appear as a free slot.
CREATE VIEW wk_shifts.schedule_days WITH (security_barrier=true) AS
 SELECT d.restaurant_key,d.work_date,d.revision,x.shifts
 FROM public.schedule_days d JOIN wk_shifts.restaurants r ON r.key=d.restaurant_key
 CROSS JOIN LATERAL (
   SELECT CASE WHEN d.shifts IS NOT NULL AND count(*)=count(p.id) THEN coalesce(jsonb_agg(jsonb_build_object(
        'employee_id',u.user_id,'role_id',p.id,'start',s->'start','end',s->'end',
        'breaks',coalesce(s->'breaks','[]'::jsonb)) ORDER BY n),'[]'::jsonb) END AS shifts
   FROM jsonb_array_elements(d.shifts) WITH ORDINALITY AS item(s,n)
   LEFT JOIN wk_shifts.users u ON u.restaurant_key=d.restaurant_key AND s->'employee_id'=to_jsonb(u.user_id)
   LEFT JOIN wk_shifts.positions p ON s->'role_id'=to_jsonb(p.id) AND NOT (s?'assignment_home')
      AND lower(btrim(p.name))=lower(btrim(u.position))
 ) x;
CREATE VIEW wk_shifts.sales_daily_plans WITH (security_barrier=true) AS
 SELECT p.restaurant_key,p.plan_date,p.amount FROM public.sales_daily_plans p
 JOIN wk_shifts.restaurants r ON r.key=p.restaurant_key;
CREATE VIEW wk_shifts.sales_records WITH (security_barrier=true) AS
 SELECT s.restaurant_key,s.sale_date,s.total_amount,
   jsonb_build_object('opening_hour',s.extra_data::jsonb->>'opening_hour',
     'check_count',s.extra_data::jsonb->>'check_count',
     'iiko_hour_checks_contribution',s.extra_data::jsonb->>'iiko_hour_checks_contribution') AS extra_data
 FROM public.sales_records s JOIN wk_shifts.restaurants r ON r.key=s.restaurant_key;
REVOKE ALL ON ALL TABLES IN SCHEMA wk_shifts FROM PUBLIC;
GRANT USAGE ON SCHEMA wk_shifts TO wk_shifts_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA wk_shifts TO wk_shifts_reader;
RESET ROLE;
DO $$ DECLARE actor text; BEGIN
 FOREACH actor IN ARRAY ARRAY['wk_times_reader','wk_shifts_reader','wk_times_owner','wk_shifts_owner'] LOOP
  IF has_database_privilege(actor,current_database(),'CREATE,TEMP')
  OR EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f') AND (
      has_table_privilege(actor,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
      OR has_any_column_privilege(actor,c.oid,'INSERT,UPDATE,REFERENCES')
      OR actor LIKE '%reader' AND has_any_column_privilege(actor,c.oid,'SELECT')))
  OR has_schema_privilege(actor,'public','CREATE')
  OR EXISTS(SELECT FROM pg_proc f JOIN pg_namespace n ON n.oid=f.pronamespace
    WHERE n.nspname='public' AND has_function_privilege(actor,f.oid,'EXECUTE'))
  THEN RAISE EXCEPTION 'HOLD: unexpected inherited privileges'; END IF;
 END LOOP;
END $$;
COMMIT;
