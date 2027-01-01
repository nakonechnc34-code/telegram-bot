\set ON_ERROR_STOP on
\if :apply
BEGIN;
LOCK TABLE public.academy_courses,public.academy_test_results,public.control_acknowledgements,public.control_check_drafts,public.control_check_photos,public.control_check_receipts,public.control_checks,public.control_document_versions,public.control_documents,public.control_draft_receipts,public.control_equipment,public.control_guest_identity_history,public.control_notifications,public.control_readings,public.control_receipt_deletions,public.control_receipt_uploads,public.control_report_version_photos,public.control_report_versions,public.control_schedules,public.control_sessions,public.control_task_history,public.control_task_photos,public.control_tasks,public.control_template_versions,public.control_templates,public.restaurants,public.users,public.control_email_outbox,public.control_email_settings IN ACCESS SHARE MODE;
\else
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\endif
SET LOCAL statement_timeout='10s';
SET LOCAL lock_timeout='1500ms';
WITH expected(name,lane) AS (VALUES
    ('academy_courses','academy'),
    ('academy_test_results','academy'),
    ('control_acknowledgements','documents'),
    ('control_check_drafts','audit_write'),
    ('control_check_photos','protected_evidence'),
    ('control_check_receipts','protected_evidence'),
    ('control_checks','audit'),
    ('control_document_versions','documents'),
    ('control_documents','documents'),
    ('control_draft_receipts','protected_evidence'),
    ('control_equipment','haccp'),
    ('control_guest_identity_history','guest_protected'),
    ('control_notifications','notification_refresh'),
    ('control_readings','haccp'),
    ('control_receipt_deletions','protected_evidence'),
    ('control_receipt_uploads','protected_evidence'),
    ('control_report_version_photos','protected_evidence'),
    ('control_report_versions','audit_versions'),
    ('control_schedules','scheduling'),
    ('control_sessions','legacy_auth_excluded'),
    ('control_task_history','tasks'),
    ('control_task_photos','protected_evidence'),
    ('control_tasks','tasks'),
    ('control_template_versions','templates'),
    ('control_templates','templates'),
    ('restaurants','directory_scope'),
    ('users','identity_projection_only'),
    ('control_email_outbox','email_worker_held'),
    ('control_email_settings','email_settings')
), actual AS (
  SELECT e.name,e.lane,c.oid,c.relkind::text kind,c.relrowsecurity rls,c.relforcerowsecurity force_rls
  FROM expected e LEFT JOIN pg_namespace n ON n.nspname='public'
  LEFT JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=e.name AND c.relkind IN ('r','p')
), columns AS (
  SELECT a.name,k.attnum,k.attname,format_type(k.atttypid,k.atttypmod) typ,k.attnotnull,k.attidentity::text identity,k.attgenerated::text generated
  FROM actual a JOIN pg_attribute k ON k.attrelid=a.oid WHERE k.attnum>0 AND NOT k.attisdropped
), colagg AS (
  SELECT name,count(*) count_cols,encode(sha256(convert_to(jsonb_agg(jsonb_build_array(attnum,attname,typ,attnotnull,identity,generated) ORDER BY attnum)::text,'UTF8')),'hex') column_digest
  FROM columns GROUP BY name
), constraints AS (
  SELECT a.name,count(k.oid) n,encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(k.conname,k.contype::text,k.convalidated,k.condeferrable,k.condeferred,pg_get_constraintdef(k.oid,false)) ORDER BY k.conname) FILTER (WHERE k.oid IS NOT NULL),'[]'::jsonb)::text,'UTF8')),'hex') digest
  FROM actual a LEFT JOIN pg_constraint k ON k.conrelid=a.oid GROUP BY a.name
), triggers AS (
  SELECT a.name,count(t.oid) n,encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(t.tgname,t.tgenabled::text,t.tgisinternal,pg_get_triggerdef(t.oid,false)) ORDER BY t.tgname) FILTER (WHERE t.oid IS NOT NULL),'[]'::jsonb)::text,'UTF8')),'hex') digest
  FROM actual a LEFT JOIN pg_trigger t ON t.tgrelid=a.oid GROUP BY a.name
), indexes AS (
  SELECT a.name,count(i.indexrelid) n,encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(c.relname,i.indisunique,i.indisvalid,pg_get_indexdef(i.indexrelid)) ORDER BY c.relname) FILTER (WHERE i.indexrelid IS NOT NULL),'[]'::jsonb)::text,'UTF8')),'hex') digest
  FROM actual a LEFT JOIN pg_index i ON i.indrelid=a.oid LEFT JOIN pg_class c ON c.oid=i.indexrelid GROUP BY a.name
), policies AS (
  SELECT a.name,count(p.oid) n,encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(p.polname,p.polcmd::text,p.polpermissive,p.polroles,pg_get_expr(p.polqual,p.polrelid,false),pg_get_expr(p.polwithcheck,p.polrelid,false)) ORDER BY p.polname) FILTER (WHERE p.oid IS NOT NULL),'[]'::jsonb)::text,'UTF8')),'hex') digest
  FROM actual a LEFT JOIN pg_policy p ON p.polrelid=a.oid GROUP BY a.name
), profile AS (
  SELECT a.name,a.lane,a.kind,a.rls,a.force_rls,coalesce(c.count_cols,0) cols,c.column_digest,coalesce(k.n,0) constraints,k.digest constraint_digest,
         coalesce(t.n,0) triggers,t.digest trigger_digest,coalesce(i.n,0) indexes,i.digest index_digest,
         coalesce(p.n,0) policies,p.digest policy_digest
  FROM actual a LEFT JOIN colagg c USING(name) LEFT JOIN constraints k USING(name) LEFT JOIN triggers t USING(name)
  LEFT JOIN indexes i USING(name) LEFT JOIN policies p USING(name)
), aggregate AS (
  SELECT count(*) expected_relations,count(kind) found_relations,sum(cols) total_columns,sum(constraints) constraints,sum(triggers) triggers,sum(indexes) indexes,sum(policies) policies,
    encode(sha256(convert_to(jsonb_agg(to_jsonb(profile) ORDER BY name)::text,'UTF8')),'hex') catalog_digest,
    jsonb_agg(name ORDER BY name) FILTER (WHERE kind IS NULL) missing_relations
  FROM profile
), identity AS (
  SELECT current_database()='postgres' AND current_user='postgres' AND session_user='postgres'
   AND current_setting('server_version_num')='170012' AND inet_server_addr() IS NULL
   AND (SELECT oid::text FROM pg_database WHERE datname=current_database())=:'expected_database_oid'
   AND (SELECT system_identifier::text FROM pg_control_system())=:'expected_system_identifier' AS ok
), required(name,col,typ) AS (VALUES
    ('academy_courses','id','integer'),
    ('academy_courses','is_published','boolean'),
    ('academy_test_results','user_id','bigint'),
    ('academy_test_results','course_id','integer'),
    ('academy_test_results','passed','boolean'),
    ('control_acknowledgements','version_id','bigint'),
    ('control_acknowledgements','user_id','bigint'),
    ('control_acknowledgements','acknowledged_at','timestamp with time zone'),
    ('control_check_photos','id','bigint'),
    ('control_check_photos','check_id','bigint'),
    ('control_check_photos','question_key','text'),
    ('control_check_photos','uploaded_by','bigint'),
    ('control_check_photos','content_type','text'),
    ('control_check_photos','content','bytea'),
    ('control_check_photos','created_at','timestamp with time zone'),
    ('control_check_photos','gallery_slot','smallint'),
    ('control_check_receipts','check_id','bigint'),
    ('control_check_receipts','content_type','text'),
    ('control_check_receipts','content','bytea'),
    ('control_check_receipts','created_at','timestamp with time zone'),
    ('control_checks','id','bigint'),
    ('control_checks','restaurant_key','text'),
    ('control_checks','version_id','bigint'),
    ('control_checks','assigned_by','bigint'),
    ('control_checks','due_at','timestamp with time zone'),
    ('control_checks','completed_by','bigint'),
    ('control_checks','completed_at','timestamp with time zone'),
    ('control_checks','answers','jsonb'),
    ('control_checks','score','numeric(5,2)'),
    ('control_checks','guest_id','bigint'),
    ('control_checks','guest_evidence_revision','bigint'),
    ('control_checks','guest_evidence_reviewed_revision','bigint'),
    ('control_checks','guest_evidence_reviewed_at','timestamp with time zone'),
    ('control_checks','guest_evidence_reviewed_by','bigint'),
    ('control_checks','report_state','text'),
    ('control_checks','report_revision','bigint'),
    ('control_checks','rework_by','bigint'),
    ('control_checks','original_completed_at','timestamp with time zone'),
    ('control_checks','self_started_by','bigint'),
    ('control_document_versions','id','bigint'),
    ('control_document_versions','document_id','bigint'),
    ('control_document_versions','version','integer'),
    ('control_document_versions','title','text'),
    ('control_document_versions','content','text'),
    ('control_document_versions','published_by','bigint'),
    ('control_document_versions','published_at','timestamp with time zone'),
    ('control_documents','id','bigint'),
    ('control_documents','category','text'),
    ('control_documents','restaurant_key','text'),
    ('control_documents','created_by','bigint'),
    ('control_documents','archived','boolean'),
    ('control_email_settings','id','smallint'),
    ('control_email_settings','enabled','boolean'),
    ('control_email_settings','resubmit','boolean'),
    ('control_email_settings','rules','jsonb'),
    ('control_email_settings','revision','bigint'),
    ('control_email_settings','updated_by','bigint'),
    ('control_email_settings','updated_at','timestamp with time zone'),
    ('control_equipment','id','bigint'),
    ('control_equipment','restaurant_key','text'),
    ('control_equipment','name','text'),
    ('control_equipment','kind','text'),
    ('control_equipment','unit','text'),
    ('control_equipment','lower_limit','numeric'),
    ('control_equipment','upper_limit','numeric'),
    ('control_equipment','created_by','bigint'),
    ('control_guest_identity_history','user_id','bigint'),
    ('control_readings','id','bigint'),
    ('control_readings','equipment_id','bigint'),
    ('control_readings','value','numeric'),
    ('control_readings','lower_limit','numeric'),
    ('control_readings','upper_limit','numeric'),
    ('control_readings','deviation','boolean'),
    ('control_readings','comment','text'),
    ('control_readings','recorded_by','bigint'),
    ('control_readings','recorded_at','timestamp with time zone'),
    ('control_report_version_photos','version_id','bigint'),
    ('control_report_version_photos','photo_id','bigint'),
    ('control_report_version_photos','question_key','text'),
    ('control_report_version_photos','gallery_slot','smallint'),
    ('control_report_version_photos','uploaded_by','bigint'),
    ('control_report_version_photos','content_type','text'),
    ('control_report_version_photos','content','bytea'),
    ('control_report_version_photos','created_at','timestamp with time zone'),
    ('control_report_versions','id','bigint'),
    ('control_report_versions','check_id','bigint'),
    ('control_report_versions','revision','bigint'),
    ('control_report_versions','actor_id','bigint'),
    ('control_report_versions','action','text'),
    ('control_report_versions','reason','text'),
    ('control_report_versions','before_state','text'),
    ('control_report_versions','after_state','text'),
    ('control_report_versions','before_answers','jsonb'),
    ('control_report_versions','after_answers','jsonb'),
    ('control_report_versions','before_score','numeric(5,2)'),
    ('control_report_versions','after_score','numeric(5,2)'),
    ('control_report_versions','before_completed_at','timestamp with time zone'),
    ('control_report_versions','created_at','timestamp with time zone'),
    ('control_schedules','id','bigint'),
    ('control_schedules','restaurant_key','text'),
    ('control_schedules','version_id','bigint'),
    ('control_schedules','created_by','bigint'),
    ('control_schedules','frequency','text'),
    ('control_schedules','next_due','timestamp with time zone'),
    ('control_schedules','anchor_day','integer'),
    ('control_schedules','active','boolean'),
    ('control_task_history','id','bigint'),
    ('control_task_history','task_id','bigint'),
    ('control_task_history','actor_id','bigint'),
    ('control_task_history','action','text'),
    ('control_task_history','details','jsonb'),
    ('control_task_history','created_at','timestamp with time zone'),
    ('control_task_photos','id','bigint'),
    ('control_task_photos','task_id','bigint'),
    ('control_task_photos','uploaded_by','bigint'),
    ('control_task_photos','content_type','text'),
    ('control_task_photos','content','bytea'),
    ('control_task_photos','created_at','timestamp with time zone'),
    ('control_tasks','id','bigint'),
    ('control_tasks','check_id','bigint'),
    ('control_tasks','question_key','text'),
    ('control_tasks','description','text'),
    ('control_tasks','critical','boolean'),
    ('control_tasks','status','text'),
    ('control_tasks','created_at','timestamp with time zone'),
    ('control_tasks','assignee_id','bigint'),
    ('control_tasks','due_at','timestamp with time zone'),
    ('control_tasks','report_active','boolean'),
    ('control_template_versions','id','bigint'),
    ('control_template_versions','template_id','bigint'),
    ('control_template_versions','version','integer'),
    ('control_template_versions','definition','jsonb'),
    ('control_template_versions','created_at','timestamp with time zone'),
    ('control_templates','id','bigint'),
    ('control_templates','title','text'),
    ('control_templates','created_by','bigint'),
    ('control_templates','created_at','timestamp with time zone'),
    ('control_templates','archived_at','timestamp with time zone'),
    ('control_templates','archived_by','bigint'),
    ('restaurants','key','text'),
    ('restaurants','name','text'),
    ('restaurants','force_status','text'),
    ('restaurants','sort','integer'),
    ('restaurants','territory_manager_id','bigint'),
    ('users','user_id','bigint'),
    ('users','login','text'),
    ('users','full_name','text'),
    ('users','position','text'),
    ('users','restaurant_key','text'),
    ('users','is_admin','boolean'),
    ('users','is_super_admin','boolean'),
    ('users','is_fired','boolean'),
    ('users','is_blocked','boolean'),
    ('users','permissions','jsonb'),
    ('users','additional_restaurant_keys','text[]'),
    ('users','office_employee','boolean'),
    ('control_email_outbox','id','bigint'),
    ('control_email_outbox','check_id','bigint'),
    ('control_email_outbox','report_revision','bigint'),
    ('control_email_outbox','recipient','text'),
    ('control_email_outbox','status','text'),
    ('control_email_outbox','attempts','integer'),
    ('control_email_outbox','created_at','timestamp with time zone'),
    ('control_email_outbox','sent_at','timestamp with time zone'),
    ('control_email_outbox','error_code','text')
), match_columns AS (
 SELECT count(*) expected_columns,count(*) FILTER(WHERE c.attname IS NOT NULL AND c.typ=r.typ) matching_columns,
 coalesce(jsonb_agg(jsonb_build_array(r.name,r.col,r.typ,c.typ) ORDER BY r.name,r.col) FILTER(WHERE c.attname IS NULL OR c.typ<>r.typ),'[]'::jsonb) mismatches
 FROM required r LEFT JOIN columns c ON c.name=r.name AND c.attname=r.col
), public_roles AS (
 SELECT NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('wokker_control_full_read_view_owner','wokker_control_full_privileged_reader'))
 AND to_regnamespace('control_full_privileged_read') IS NULL AS absent,
 NOT EXISTS(SELECT FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a WHERE n.nspname='public' AND a.grantee=0 AND a.privilege_type='CREATE') AND NOT EXISTS(SELECT FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.datname=current_database() AND a.grantee=0 AND a.privilege_type='TEMPORARY') AS public_safe
), plan AS (
 SELECT jsonb_build_object('kind','WOKKER_CONTROL_PRIVILEGED_READ_NOLOGIN_PLAN_V1','catalog_digest',catalog_digest,
 'expected_catalog_digest',:'expected_catalog_digest','target_db_oid',:'expected_database_oid','target_system_id',:'expected_system_identifier',
 'identity_ok',identity.ok,'relations',found_relations,'columns',matching_columns,'expected_columns',expected_columns,'column_mismatches',mismatches,
 'roles_absent',absent,'public_safe',public_safe,'views',23,'role_nologin',true,'business_writes',false,'provider_calls',false,'public_ingress',false) p,
 identity.ok AND found_relations=29 AND catalog_digest=:'expected_catalog_digest' AND expected_columns=165 AND matching_columns=165 AND absent AND public_safe AS ok
 FROM aggregate,identity,match_columns,public_roles
)
SELECT p::text AS plan_json,encode(sha256(convert_to(p::text,'UTF8')),'hex') AS plan_pin,ok AS gate FROM plan
\gset
\echo :plan_json
\echo CONTROL_PRIVILEGED_READ_NOLOGIN_PLAN_SHA256 :plan_pin
\if :gate
\else
\echo HOLD_CONTROL_PRIVILEGED_READ_NOLOGIN_CATALOG
ROLLBACK;
SELECT 1/0;
\endif
\if :apply
SELECT 1/CASE WHEN :'approved_plan'=:'plan_pin' AND :'approval_ref' ~ '^[a-f0-9]{64}$' AND :'approval_ref'<>:'plan_pin' AND :'approval_ref'<>repeat('0',64) THEN 1 ELSE 0 END AS approved
\gset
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

-- Transactional final capability proof. Never activate LOGIN or touch pg_hba.
WITH r AS (SELECT * FROM pg_roles WHERE rolname IN ('wokker_control_full_read_view_owner','wokker_control_full_privileged_reader')),
v AS (SELECT c.oid,c.relname,c.relowner,c.reloptions,pg_get_viewdef(c.oid,false) definition FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='control_full_privileged_read' AND c.relkind='v'),
required(name,col) AS (VALUES
    ('academy_courses','id'),
    ('academy_courses','is_published'),
    ('academy_test_results','user_id'),
    ('academy_test_results','course_id'),
    ('academy_test_results','passed'),
    ('control_acknowledgements','version_id'),
    ('control_acknowledgements','user_id'),
    ('control_acknowledgements','acknowledged_at'),
    ('control_check_photos','id'),
    ('control_check_photos','check_id'),
    ('control_check_photos','question_key'),
    ('control_check_photos','uploaded_by'),
    ('control_check_photos','content_type'),
    ('control_check_photos','content'),
    ('control_check_photos','created_at'),
    ('control_check_photos','gallery_slot'),
    ('control_check_receipts','check_id'),
    ('control_check_receipts','content_type'),
    ('control_check_receipts','content'),
    ('control_check_receipts','created_at'),
    ('control_checks','id'),
    ('control_checks','restaurant_key'),
    ('control_checks','version_id'),
    ('control_checks','assigned_by'),
    ('control_checks','due_at'),
    ('control_checks','completed_by'),
    ('control_checks','completed_at'),
    ('control_checks','answers'),
    ('control_checks','score'),
    ('control_checks','guest_id'),
    ('control_checks','guest_evidence_revision'),
    ('control_checks','guest_evidence_reviewed_revision'),
    ('control_checks','guest_evidence_reviewed_at'),
    ('control_checks','guest_evidence_reviewed_by'),
    ('control_checks','report_state'),
    ('control_checks','report_revision'),
    ('control_checks','rework_by'),
    ('control_checks','original_completed_at'),
    ('control_checks','self_started_by'),
    ('control_document_versions','id'),
    ('control_document_versions','document_id'),
    ('control_document_versions','version'),
    ('control_document_versions','title'),
    ('control_document_versions','content'),
    ('control_document_versions','published_by'),
    ('control_document_versions','published_at'),
    ('control_documents','id'),
    ('control_documents','category'),
    ('control_documents','restaurant_key'),
    ('control_documents','created_by'),
    ('control_documents','archived'),
    ('control_email_settings','id'),
    ('control_email_settings','enabled'),
    ('control_email_settings','resubmit'),
    ('control_email_settings','rules'),
    ('control_email_settings','revision'),
    ('control_email_settings','updated_by'),
    ('control_email_settings','updated_at'),
    ('control_equipment','id'),
    ('control_equipment','restaurant_key'),
    ('control_equipment','name'),
    ('control_equipment','kind'),
    ('control_equipment','unit'),
    ('control_equipment','lower_limit'),
    ('control_equipment','upper_limit'),
    ('control_equipment','created_by'),
    ('control_guest_identity_history','user_id'),
    ('control_readings','id'),
    ('control_readings','equipment_id'),
    ('control_readings','value'),
    ('control_readings','lower_limit'),
    ('control_readings','upper_limit'),
    ('control_readings','deviation'),
    ('control_readings','comment'),
    ('control_readings','recorded_by'),
    ('control_readings','recorded_at'),
    ('control_report_version_photos','version_id'),
    ('control_report_version_photos','photo_id'),
    ('control_report_version_photos','question_key'),
    ('control_report_version_photos','gallery_slot'),
    ('control_report_version_photos','uploaded_by'),
    ('control_report_version_photos','content_type'),
    ('control_report_version_photos','content'),
    ('control_report_version_photos','created_at'),
    ('control_report_versions','id'),
    ('control_report_versions','check_id'),
    ('control_report_versions','revision'),
    ('control_report_versions','actor_id'),
    ('control_report_versions','action'),
    ('control_report_versions','reason'),
    ('control_report_versions','before_state'),
    ('control_report_versions','after_state'),
    ('control_report_versions','before_answers'),
    ('control_report_versions','after_answers'),
    ('control_report_versions','before_score'),
    ('control_report_versions','after_score'),
    ('control_report_versions','before_completed_at'),
    ('control_report_versions','created_at'),
    ('control_schedules','id'),
    ('control_schedules','restaurant_key'),
    ('control_schedules','version_id'),
    ('control_schedules','created_by'),
    ('control_schedules','frequency'),
    ('control_schedules','next_due'),
    ('control_schedules','anchor_day'),
    ('control_schedules','active'),
    ('control_task_history','id'),
    ('control_task_history','task_id'),
    ('control_task_history','actor_id'),
    ('control_task_history','action'),
    ('control_task_history','details'),
    ('control_task_history','created_at'),
    ('control_task_photos','id'),
    ('control_task_photos','task_id'),
    ('control_task_photos','uploaded_by'),
    ('control_task_photos','content_type'),
    ('control_task_photos','content'),
    ('control_task_photos','created_at'),
    ('control_tasks','id'),
    ('control_tasks','check_id'),
    ('control_tasks','question_key'),
    ('control_tasks','description'),
    ('control_tasks','critical'),
    ('control_tasks','status'),
    ('control_tasks','created_at'),
    ('control_tasks','assignee_id'),
    ('control_tasks','due_at'),
    ('control_tasks','report_active'),
    ('control_template_versions','id'),
    ('control_template_versions','template_id'),
    ('control_template_versions','version'),
    ('control_template_versions','definition'),
    ('control_template_versions','created_at'),
    ('control_templates','id'),
    ('control_templates','title'),
    ('control_templates','created_by'),
    ('control_templates','created_at'),
    ('control_templates','archived_at'),
    ('control_templates','archived_by'),
    ('restaurants','key'),
    ('restaurants','name'),
    ('restaurants','force_status'),
    ('restaurants','sort'),
    ('restaurants','territory_manager_id'),
    ('users','user_id'),
    ('users','login'),
    ('users','full_name'),
    ('users','position'),
    ('users','restaurant_key'),
    ('users','is_admin'),
    ('users','is_super_admin'),
    ('users','is_fired'),
    ('users','is_blocked'),
    ('users','permissions'),
    ('users','additional_restaurant_keys'),
    ('users','office_employee'),
    ('control_email_outbox','id'),
    ('control_email_outbox','check_id'),
    ('control_email_outbox','report_revision'),
    ('control_email_outbox','recipient'),
    ('control_email_outbox','status'),
    ('control_email_outbox','attempts'),
    ('control_email_outbox','created_at'),
    ('control_email_outbox','sent_at'),
    ('control_email_outbox','error_code')
), owner_grants AS (
 SELECT n.nspname ns,c.relname name,a.attname col FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid
 WHERE n.nspname='public' AND c.relkind IN('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped AND has_column_privilege('wokker_control_full_read_view_owner',c.oid,a.attnum,'SELECT')
), effective AS (
 SELECT n.nspname ns,p.proname,p.prosecdef,p.prorettype FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname NOT IN('pg_catalog','information_schema') AND p.prorettype NOT IN('trigger'::regtype,'event_trigger'::regtype) AND has_function_privilege('wokker_control_full_privileged_reader',p.oid,'EXECUTE')
), result AS (
 SELECT (SELECT count(*)=2 AND bool_and(NOT(rolcanlogin OR rolinherit OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls) AND rolconnlimit=0) FROM r)
 AND NOT EXISTS(SELECT FROM pg_authid a JOIN r ON r.oid=a.oid WHERE a.rolpassword IS NOT NULL)
 AND NOT EXISTS(SELECT FROM pg_auth_members WHERE member IN(SELECT oid FROM r) OR roleid IN(SELECT oid FROM r))
 AND (SELECT count(*)=23 AND bool_and(relowner=(SELECT oid FROM r WHERE rolname='wokker_control_full_read_view_owner') AND ('security_barrier=true'=ANY(reloptions)) IS TRUE AND has_table_privilege('wokker_control_full_privileged_reader',oid,'SELECT') AND NOT has_table_privilege('wokker_control_full_privileged_reader',oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')) FROM v)
 AND NOT EXISTS(SELECT name,col FROM owner_grants EXCEPT SELECT name,col FROM required)
 AND NOT EXISTS(SELECT name,col FROM required EXCEPT SELECT name,col FROM owner_grants)
 AND NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN('pg_catalog','information_schema','control_full_privileged_read') AND left(n.nspname,3)<>'pg_' AND c.relkind IN('r','p','v','m','f') AND (has_table_privilege('wokker_control_full_privileged_reader',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege('wokker_control_full_privileged_reader',c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
 AND NOT EXISTS(SELECT FROM pg_class c WHERE c.relkind='S' AND (has_sequence_privilege('wokker_control_full_privileged_reader',c.oid,'USAGE,SELECT,UPDATE') OR has_sequence_privilege('wokker_control_full_read_view_owner',c.oid,'USAGE,SELECT,UPDATE')))
 AND NOT EXISTS(SELECT FROM effective WHERE prosecdef OR ns NOT IN('public','control_full_privileged_read') OR (ns='public' AND proname NOT IN('control_email_recipients','control_guest_evidence_public','wokker_medbook_flagged_policy_v1','wokker_specialist_position')) OR (ns='control_full_privileged_read' AND proname<>'control_guest_evidence_public'))
 AND (SELECT count(*)=5 FROM effective)
 AND NOT has_database_privilege('wokker_control_full_privileged_reader',current_database(),'TEMP')
 AND NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg_%' AND has_schema_privilege('wokker_control_full_privileged_reader',n.oid,'CREATE'))
 AS ok
)
SELECT ok AS post_ok,(SELECT encode(sha256(convert_to(jsonb_agg(jsonb_build_array(relname,definition,reloptions) ORDER BY relname)::text,'UTF8')),'hex') FROM v) AS view_digest FROM result
\gset
\if :post_ok
COMMIT;
\echo CONTROL_PRIVILEGED_READ_NOLOGIN_APPLIED_HOLD_PEER :view_digest
\else
ROLLBACK;
\echo HOLD_CONTROL_PRIVILEGED_READ_POSTVERIFY
SELECT 1/0;
\endif
\else
ROLLBACK;
\echo CONTROL_PRIVILEGED_READ_NOLOGIN_REVIEW_ONLY
\endif
