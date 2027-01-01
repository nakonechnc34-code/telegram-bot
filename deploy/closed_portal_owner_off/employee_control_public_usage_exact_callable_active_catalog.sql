-- READ ONLY. Post-provision proof for exact #1120 active private LOGIN (reader only).
-- No business rows, passwords, role changes or runtime activation.
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='1s';
SET LOCAL search_path=pg_catalog;
WITH expected(rel,cols) AS (VALUES
 ('restaurants',ARRAY['force_status','key','name','territory_manager_id']::text[]),
 ('control_checks',ARRAY['answers','completed_at','due_at','guest_id','id','report_state','restaurant_key','rework_by','score','self_started_by','version_id']::text[]),
 ('control_template_versions',ARRAY['definition','id']::text[]),
 ('control_check_photos',ARRAY['check_id','question_key']::text[])
), roles AS (
 SELECT * FROM pg_authid WHERE rolname IN ('wokker_control_read','wokker_control_read_owner')
), reader AS (SELECT * FROM roles WHERE rolname='wokker_control_read'),
 owner AS (SELECT * FROM roles WHERE rolname='wokker_control_read_owner'),
 target AS (SELECT * FROM pg_namespace WHERE nspname='wokker_control_read_views'),
 projection AS (
 SELECT c.oid,c.relname,c.relowner,c.relkind,c.reloptions,
 ARRAY(SELECT a.attname::text FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attname) AS cols
 FROM pg_class c JOIN target n ON n.oid=c.relnamespace WHERE c.relkind IN ('r','p','v','m','f','S')
), app_rel AS (
 SELECT c.oid,c.relname,c.relkind,n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f','S')
), owner_source_cols AS (
 SELECT c.nspname,c.relname,a.attname::text FROM app_rel c JOIN pg_attribute a ON a.attrelid=c.oid
 CROSS JOIN owner o WHERE c.nspname<>'wokker_control_read_views' AND c.relkind<>'S'
 AND a.attnum>0 AND NOT a.attisdropped AND has_column_privilege(o.oid,c.oid,a.attnum,'SELECT')
), owner_expected_cols AS (
 SELECT 'public'::name AS nspname,rel,unnest(cols) AS col FROM expected
), checks AS (
 SELECT
 (SELECT count(*) FROM roles)=2 AND NOT EXISTS(SELECT 1 FROM roles r
  WHERE (r.rolname='wokker_control_read' AND (NOT r.rolcanlogin OR r.rolconnlimit<>2)) OR (r.rolname='wokker_control_read_owner' AND r.rolcanlogin) OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls OR r.rolinherit OR r.rolpassword IS NOT NULL
  OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)) AS reader_login_only,
 EXISTS(SELECT 1 FROM target n JOIN owner o ON n.nspowner=o.oid JOIN reader r ON true
 WHERE has_schema_privilege(r.oid,n.oid,'USAGE') AND NOT has_schema_privilege(r.oid,n.oid,'CREATE')
 AND has_schema_privilege(r.oid,'public','USAGE') AND NOT has_schema_privilege(r.oid,'public','CREATE')
 AND NOT EXISTS(SELECT 1 FROM pg_namespace x WHERE x.nspname !~ '^pg_' AND x.nspname NOT IN ('information_schema','public','wokker_control_read_views')
  AND (has_schema_privilege(r.oid,x.oid,'USAGE,CREATE') OR has_schema_privilege(o.oid,x.oid,'USAGE,CREATE')))
 AND NOT has_database_privilege(r.oid,current_database(),'TEMP,CREATE')
 AND NOT has_database_privilege(o.oid,current_database(),'TEMP,CREATE')
 AND NOT EXISTS(SELECT 1 FROM pg_namespace z CROSS JOIN LATERAL aclexplode(z.nspacl) a WHERE z.nspname='public' AND a.grantee=r.oid)
 ) AS schema_acl,
 (SELECT count(*) FROM projection)=4 AND (SELECT count(*) FROM projection p JOIN expected e ON p.relname=e.rel JOIN owner o ON p.relowner=o.oid
  WHERE p.relkind='v' AND 'security_barrier=true'=ANY(p.reloptions) AND 'security_invoker=false'=ANY(p.reloptions) AND p.cols=e.cols)=4 AS four_exact_views,
 EXISTS(SELECT 1 FROM reader r WHERE
 (SELECT count(*) FROM projection p WHERE has_table_privilege(r.oid,p.oid,'SELECT')
  AND NOT has_table_privilege(r.oid,p.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES'))=4
 AND NOT EXISTS(SELECT 1 FROM app_rel c WHERE c.relkind<>'S' AND c.oid NOT IN(SELECT oid FROM projection)
  AND (has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES') OR has_any_column_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
 AND NOT EXISTS(SELECT 1 FROM app_rel c WHERE c.relkind='S' AND has_sequence_privilege(r.oid,c.oid,'USAGE,SELECT,UPDATE'))) AS reader_acl,
 (SELECT count(*) FROM owner_source_cols)=19
 AND NOT EXISTS(SELECT nspname,relname,attname FROM owner_source_cols EXCEPT SELECT nspname,rel,col FROM owner_expected_cols)
 AND EXISTS(SELECT 1 FROM owner o WHERE NOT EXISTS(SELECT 1 FROM app_rel c WHERE c.nspname<>'wokker_control_read_views' AND
  CASE WHEN c.relkind='S' THEN has_sequence_privilege(o.oid,c.oid,'USAGE,SELECT,UPDATE')
  ELSE has_table_privilege(o.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES') OR has_any_column_privilege(o.oid,c.oid,'INSERT,UPDATE,REFERENCES') END)) AS owner_minimum_acl,
 EXISTS(SELECT 1 FROM reader r JOIN pg_db_role_setting s ON s.setrole=r.oid AND s.setdatabase=(SELECT oid FROM pg_database WHERE datname=current_database())
  WHERE cardinality(s.setconfig)=2 AND 'default_transaction_read_only=on'=ANY(s.setconfig)
  AND EXISTS(SELECT 1 FROM unnest(s.setconfig) a WHERE replace(a,' ','')='search_path=wokker_control_read_views,pg_catalog')) AS reader_guc,
 CASE WHEN (SELECT count(*) FROM projection WHERE relkind='v')=4 THEN
 (SELECT encode(sha256(convert_to(jsonb_agg(jsonb_build_array(relname,pg_get_viewdef(oid,true)) ORDER BY relname)::text,'UTF8')),'hex') FROM projection WHERE relkind='v') END AS view_digest
)
SELECT CASE WHEN reader_login_only AND schema_acl AND four_exact_views AND reader_acl AND owner_minimum_acl AND reader_guc THEN 'CONTROL_LOGIN_CATALOG_OK_HOLD_PRIVATE_RUNTIME' ELSE 'HOLD_CONTROL_POSTPROVISION_ACL' END,
 reader_login_only,schema_acl,four_exact_views,reader_acl,owner_minimum_acl,reader_guc,view_digest FROM checks;
ROLLBACK;
