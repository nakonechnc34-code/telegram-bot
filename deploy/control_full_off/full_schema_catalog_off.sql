\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='5s';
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
)
SELECT jsonb_build_object('kind','CONTROL_FULL_ORIGINAL_METADATA_ONLY_V1','identity_ok',identity.ok,'expected_relations',expected_relations,'found_relations',found_relations,'total_columns',total_columns,
    'constraints',constraints,'triggers',triggers,'indexes',indexes,'policies',policies,'catalog_digest',catalog_digest,
    'missing_relations',coalesce(missing_relations,'[]'::jsonb),'activation_allowed',false,'business_rows_read',0)
FROM aggregate,identity;
ROLLBACK;
