\set ON_ERROR_STOP on
-- This is deliberately a GitHub fixture-only DDL candidate. NO actual apply.
BEGIN;
DO $$
BEGIN
 IF current_setting('application_name')<>'wokker_control_projection_github_ci' OR current_user<>'postgres'
    OR current_database()<>'postgres' OR current_setting('server_version_num')<>'170012'
    OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('wokker_control_full_read_view_owner','wokker_control_full_privileged_reader'))
    OR to_regnamespace('control_full_privileged_read') IS NOT NULL THEN
   RAISE EXCEPTION 'HOLD fixture only';
 END IF;
END $$;
CREATE ROLE wokker_control_full_read_view_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE ROLE wokker_control_full_privileged_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 0;
CREATE SCHEMA control_full_privileged_read AUTHORIZATION wokker_control_full_read_view_owner;
REVOKE ALL ON SCHEMA control_full_privileged_read FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO wokker_control_full_read_view_owner;
GRANT USAGE ON SCHEMA control_full_privileged_read TO wokker_control_full_privileged_reader;
GRANT SELECT (id,is_published) ON public.academy_courses TO wokker_control_full_read_view_owner;
GRANT SELECT (user_id,course_id,passed) ON public.academy_test_results TO wokker_control_full_read_view_owner;
GRANT SELECT (version_id,user_id,acknowledged_at) ON public.control_acknowledgements TO wokker_control_full_read_view_owner;
GRANT SELECT (id,check_id,question_key,uploaded_by,content_type,content,created_at,gallery_slot) ON public.control_check_photos TO wokker_control_full_read_view_owner;
GRANT SELECT (check_id,content_type,content,created_at) ON public.control_check_receipts TO wokker_control_full_read_view_owner;
GRANT SELECT (id,restaurant_key,version_id,assigned_by,due_at,completed_by,completed_at,answers,score,guest_id,guest_evidence_revision,guest_evidence_reviewed_revision,guest_evidence_reviewed_at,guest_evidence_reviewed_by,report_state,report_revision,rework_by,original_completed_at,self_started_by) ON public.control_checks TO wokker_control_full_read_view_owner;
GRANT SELECT (id,document_id,version,title,content,published_by,published_at) ON public.control_document_versions TO wokker_control_full_read_view_owner;
GRANT SELECT (id,category,restaurant_key,created_by,archived) ON public.control_documents TO wokker_control_full_read_view_owner;
GRANT SELECT (id,enabled,resubmit,rules,revision,updated_by,updated_at) ON public.control_email_settings TO wokker_control_full_read_view_owner;
GRANT SELECT (id,restaurant_key,name,kind,unit,lower_limit,upper_limit,created_by) ON public.control_equipment TO wokker_control_full_read_view_owner;
GRANT SELECT (user_id) ON public.control_guest_identity_history TO wokker_control_full_read_view_owner;
GRANT SELECT (id,equipment_id,value,lower_limit,upper_limit,deviation,comment,recorded_by,recorded_at) ON public.control_readings TO wokker_control_full_read_view_owner;
GRANT SELECT (version_id,photo_id,question_key,gallery_slot,uploaded_by,content_type,content,created_at) ON public.control_report_version_photos TO wokker_control_full_read_view_owner;
GRANT SELECT (id,check_id,revision,actor_id,action,reason,before_state,after_state,before_answers,after_answers,before_score,after_score,before_completed_at,created_at) ON public.control_report_versions TO wokker_control_full_read_view_owner;
GRANT SELECT (id,restaurant_key,version_id,created_by,frequency,next_due,anchor_day,active) ON public.control_schedules TO wokker_control_full_read_view_owner;
GRANT SELECT (id,task_id,actor_id,action,details,created_at) ON public.control_task_history TO wokker_control_full_read_view_owner;
GRANT SELECT (id,task_id,uploaded_by,content_type,content,created_at) ON public.control_task_photos TO wokker_control_full_read_view_owner;
GRANT SELECT (id,check_id,question_key,description,critical,status,created_at,assignee_id,due_at,report_active) ON public.control_tasks TO wokker_control_full_read_view_owner;
GRANT SELECT (id,template_id,version,definition,created_at) ON public.control_template_versions TO wokker_control_full_read_view_owner;
GRANT SELECT (id,title,created_by,created_at,archived_at,archived_by) ON public.control_templates TO wokker_control_full_read_view_owner;
GRANT SELECT (key,name,force_status,sort,territory_manager_id) ON public.restaurants TO wokker_control_full_read_view_owner;
GRANT SELECT (user_id,login,full_name,position,restaurant_key,is_admin,is_super_admin,is_fired,is_blocked,permissions,additional_restaurant_keys,office_employee) ON public.users TO wokker_control_full_read_view_owner;
GRANT SELECT (id,check_id,report_revision,recipient,status,attempts,created_at,sent_at,error_code) ON public.control_email_outbox TO wokker_control_full_read_view_owner;
SET ROLE wokker_control_full_read_view_owner;
CREATE VIEW control_full_privileged_read.academy_courses WITH (security_barrier=true) AS SELECT id,is_published FROM public.academy_courses;
CREATE VIEW control_full_privileged_read.academy_test_results WITH (security_barrier=true) AS SELECT user_id,course_id,passed FROM public.academy_test_results;
CREATE VIEW control_full_privileged_read.control_acknowledgements WITH (security_barrier=true) AS SELECT version_id,user_id,acknowledged_at FROM public.control_acknowledgements;
CREATE VIEW control_full_privileged_read.control_check_photos WITH (security_barrier=true) AS SELECT id,check_id,question_key,uploaded_by,content_type,content,created_at,gallery_slot FROM public.control_check_photos;
CREATE VIEW control_full_privileged_read.control_check_receipts WITH (security_barrier=true) AS SELECT check_id,content_type,content,created_at FROM public.control_check_receipts;
CREATE VIEW control_full_privileged_read.control_checks WITH (security_barrier=true) AS SELECT id,restaurant_key,version_id,assigned_by,due_at,completed_by,completed_at,answers,score,guest_id,guest_evidence_revision,guest_evidence_reviewed_revision,guest_evidence_reviewed_at,guest_evidence_reviewed_by,report_state,report_revision,rework_by,original_completed_at,self_started_by FROM public.control_checks;
CREATE VIEW control_full_privileged_read.control_document_versions WITH (security_barrier=true) AS SELECT id,document_id,version,title,content,published_by,published_at FROM public.control_document_versions;
CREATE VIEW control_full_privileged_read.control_documents WITH (security_barrier=true) AS SELECT id,category,restaurant_key,created_by,archived FROM public.control_documents;
CREATE VIEW control_full_privileged_read.control_email_settings WITH (security_barrier=true) AS SELECT id,enabled,resubmit,rules,revision,updated_by,updated_at FROM public.control_email_settings;
CREATE VIEW control_full_privileged_read.control_equipment WITH (security_barrier=true) AS SELECT id,restaurant_key,name,kind,unit,lower_limit,upper_limit,created_by FROM public.control_equipment;
CREATE VIEW control_full_privileged_read.control_guest_identity_history WITH (security_barrier=true) AS SELECT user_id FROM public.control_guest_identity_history;
CREATE VIEW control_full_privileged_read.control_readings WITH (security_barrier=true) AS SELECT id,equipment_id,value,lower_limit,upper_limit,deviation,comment,recorded_by,recorded_at FROM public.control_readings;
CREATE VIEW control_full_privileged_read.control_report_version_photos WITH (security_barrier=true) AS SELECT version_id,photo_id,question_key,gallery_slot,uploaded_by,content_type,content,created_at FROM public.control_report_version_photos;
CREATE VIEW control_full_privileged_read.control_report_versions WITH (security_barrier=true) AS SELECT id,check_id,revision,actor_id,action,reason,before_state,after_state,before_answers,after_answers,before_score,after_score,before_completed_at,created_at FROM public.control_report_versions;
CREATE VIEW control_full_privileged_read.control_schedules WITH (security_barrier=true) AS SELECT id,restaurant_key,version_id,created_by,frequency,next_due,anchor_day,active FROM public.control_schedules;
CREATE VIEW control_full_privileged_read.control_task_history WITH (security_barrier=true) AS SELECT id,task_id,actor_id,action,details,created_at FROM public.control_task_history;
CREATE VIEW control_full_privileged_read.control_task_photos WITH (security_barrier=true) AS SELECT id,task_id,uploaded_by,content_type,content,created_at FROM public.control_task_photos;
CREATE VIEW control_full_privileged_read.control_tasks WITH (security_barrier=true) AS SELECT id,check_id,question_key,description,critical,status,created_at,assignee_id,due_at,report_active FROM public.control_tasks;
CREATE VIEW control_full_privileged_read.control_template_versions WITH (security_barrier=true) AS SELECT id,template_id,version,definition,created_at FROM public.control_template_versions;
CREATE VIEW control_full_privileged_read.control_templates WITH (security_barrier=true) AS SELECT id,title,created_by,created_at,archived_at,archived_by FROM public.control_templates;
CREATE VIEW control_full_privileged_read.restaurants WITH (security_barrier=true) AS SELECT key,name,force_status,sort,territory_manager_id FROM public.restaurants;
CREATE VIEW control_full_privileged_read.users WITH (security_barrier=true) AS SELECT user_id,login,full_name,position,restaurant_key,is_admin,is_super_admin,is_fired,is_blocked,permissions,additional_restaurant_keys,office_employee FROM public.users;
-- Preserve exact 025 immediate-evidence semantics on the projection row type.
CREATE FUNCTION control_full_privileged_read.control_guest_evidence_public(c control_full_privileged_read.control_checks)
RETURNS boolean LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=control_full_privileged_read,pg_catalog AS $$
 SELECT (($1).guest_id IS NULL AND NOT EXISTS (
   SELECT 1 FROM control_full_privileged_read.control_template_versions v WHERE v.id=($1).version_id
   AND v.definition->>'category'='mystery_guest'
 )) OR ($1).completed_at IS NOT NULL;
$$;
REVOKE ALL ON FUNCTION control_full_privileged_read.control_guest_evidence_public(control_full_privileged_read.control_checks) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION control_full_privileged_read.control_guest_evidence_public(control_full_privileged_read.control_checks) TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.academy_courses TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.academy_test_results TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_acknowledgements TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_check_photos TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_check_receipts TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_checks TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_document_versions TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_documents TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_email_settings TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_equipment TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_guest_identity_history TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_readings TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_report_version_photos TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_report_versions TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_schedules TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_task_history TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_task_photos TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_tasks TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_template_versions TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.control_templates TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.restaurants TO wokker_control_full_privileged_reader;
GRANT SELECT ON control_full_privileged_read.users TO wokker_control_full_privileged_reader;
CREATE VIEW control_full_privileged_read.control_email_outbox WITH (security_barrier=true) AS SELECT id,check_id,report_revision,recipient,status,attempts,created_at,sent_at,error_code FROM public.control_email_outbox;
GRANT SELECT ON control_full_privileged_read.control_email_outbox TO wokker_control_full_privileged_reader;
RESET ROLE;
ALTER ROLE wokker_control_full_privileged_reader SET default_transaction_read_only TO on;
ALTER ROLE wokker_control_full_privileged_reader SET search_path TO control_full_privileged_read,pg_catalog;
COMMIT;
