-- OFF. Stop new reads and drain both peers first. Never remove other objects.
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
DROP VIEW wk_shifts.sales_records,wk_shifts.sales_daily_plans,wk_shifts.schedule_days,
    wk_shifts.schedule_restaurant_settings,wk_shifts.schedule_restaurant_hours,wk_shifts.schedule_role_rules;
DROP VIEW wk_shifts.positions,wk_shifts.users;
DROP VIEW wk_shifts.restaurants;
DROP VIEW wk_times.approvals,wk_times.imports,wk_times.records,wk_times.workspace,wk_times.rounding;
DROP VIEW wk_times.users;
DROP VIEW wk_times.restaurants;
DROP SCHEMA wk_shifts,wk_times;
REVOKE USAGE ON SCHEMA public FROM wk_times_owner,wk_shifts_owner;
REVOKE SELECT(key,name,territory_manager_id,force_status) ON public.restaurants FROM wk_times_owner;
REVOKE SELECT(user_id,restaurant_key,full_name,position,is_fired,is_admin,login) ON public.users FROM wk_times_owner;
REVOKE SELECT(user_id) ON public.control_guest_identity_history FROM wk_times_owner;
REVOKE SELECT(singleton,name,default_month,suggestions,revision) ON public.timesheet_workspace_settings FROM wk_times_owner;
REVOKE SELECT(singleton,step_minutes) ON public.timesheet_rounding_settings FROM wk_times_owner;
REVOKE SELECT(user_id,work_date,hours,status,restaurant_key,start_time,end_time) ON public.timesheet_records FROM wk_times_owner;
REVOKE SELECT(user_id,work_date,worked_minutes,status,restaurant_key) ON public.attendance_import_days FROM wk_times_owner;
REVOKE SELECT(restaurant_key,month_start,status) ON public.timesheet_approvals FROM wk_times_owner;
REVOKE SELECT(key,name,territory_manager_id,force_status,sort,hours) ON public.restaurants FROM wk_shifts_owner;
REVOKE SELECT(user_id,restaurant_key,full_name,position,is_fired) ON public.users FROM wk_shifts_owner;
REVOKE SELECT(user_id) ON public.control_guest_identity_history FROM wk_shifts_owner;
REVOKE SELECT(id,name,is_archived,sort) ON public.positions FROM wk_shifts_owner;
REVOKE SELECT(position_id,hourly_rate,min_shift_minutes,max_shift_minutes,minimum_present) ON public.schedule_role_rules FROM wk_shifts_owner;
REVOKE SELECT(restaurant_key,fot_percent,revision) ON public.schedule_restaurant_settings FROM wk_shifts_owner;
REVOKE SELECT(restaurant_key,weekday,open_minute,close_minute) ON public.schedule_restaurant_hours FROM wk_shifts_owner;
REVOKE SELECT(restaurant_key,work_date,revision,shifts) ON public.schedule_days FROM wk_shifts_owner;
REVOKE SELECT(restaurant_key,plan_date,amount) ON public.sales_daily_plans FROM wk_shifts_owner;
REVOKE SELECT(restaurant_key,sale_date,total_amount,extra_data) ON public.sales_records FROM wk_shifts_owner;
DROP ROLE wk_shifts_reader,wk_times_reader,wk_times_owner,wk_shifts_owner;
COMMIT;
