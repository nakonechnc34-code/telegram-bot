-- READ-ONLY supplementary ACL catalogue. Presence is NOT activation readiness.
-- Execute with the exact proposed owner and a trusted catalogue reader separately.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='5s';
SET LOCAL lock_timeout='2s';
WITH ns AS (
 SELECT oid,nspname,nspowner,nspacl FROM pg_namespace
 WHERE nspname IN ('public','wokker_push_runtime','wokker_push_policy','wokker_push_schedule',
 'wokker_ios_news','wokker_ios_news_queue','wokker_work')
), rel AS (
 SELECT c.*,n.nspname FROM pg_class c JOIN ns n ON n.oid=c.relnamespace
 WHERE c.relkind IN ('r','p','v','m','S','f') AND
  (n.nspname<>'public' OR c.relname LIKE 'wokker_notification%' OR c.relname LIKE 'wokker_native_push%'
   OR c.relname IN ('news','users','web_sessions','positions','restaurants','control_guest_identity_history','schedule_days','schedule_day_publications'))
), funcs AS (
 SELECT p.*,n.nspname FROM pg_proc p JOIN ns n ON n.oid=p.pronamespace
 WHERE p.prokind IN ('f','p') AND (n.nspname<>'public' OR p.proname LIKE 'wokker_notification%' OR p.proname LIKE 'wokker_native_push%')
), roles AS (
 SELECT * FROM pg_roles WHERE rolname IN
 ('anon','authenticated','service_role','authenticator','wokker_push_news_definer','wokker_push_schedule_definer',
 'wokker_push_news_sender','wokker_push_schedule_sender','wokker_push_ios_sender','wokker_work_portal',current_user,session_user)
), api_roles AS (SELECT * FROM roles WHERE rolname IN ('anon','authenticated','service_role','authenticator')),
 owners AS (
 SELECT oid FROM roles UNION SELECT relowner FROM rel UNION SELECT proowner FROM funcs UNION SELECT nspowner FROM ns
), acl AS (
 SELECT concat(nspname,'.',relname) AS object, 'relation' AS kind,
   x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM rel CROSS JOIN LATERAL aclexplode(coalesce(relacl,acldefault(CASE WHEN relkind='S' THEN 's'::"char" ELSE 'r'::"char" END,relowner))) x
 UNION ALL
 SELECT concat(r.nspname,'.',r.relname,'.',a.attname),'column',
   x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM rel r JOIN pg_attribute a ON a.attrelid=r.oid AND a.attnum>0 AND NOT a.attisdropped
 CROSS JOIN LATERAL aclexplode(a.attacl) x
 UNION ALL
 SELECT concat(nspname,'.',proname,'(',pg_get_function_identity_arguments(oid),')'),'function',
   x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM funcs CROSS JOIN LATERAL aclexplode(coalesce(proacl,acldefault('f',proowner))) x
 UNION ALL
 SELECT nspname,'schema',x.grantor,x.grantee,x.privilege_type,x.is_grantable
 FROM ns CROSS JOIN LATERAL aclexplode(coalesce(nspacl,acldefault('n',nspowner))) x
), defaults AS (
 SELECT pg_get_userbyid(d.defaclrole) AS creator,coalesce(n.nspname,'GLOBAL') AS schema,d.defaclobjtype::text AS object_type,
   CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END AS grantee,
   x.privilege_type AS privilege,x.is_grantable
 FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid=d.defaclnamespace
 CROSS JOIN LATERAL aclexplode(d.defaclacl) x
 WHERE d.defaclrole IN(SELECT oid FROM owners) AND (d.defaclnamespace=0 OR d.defaclnamespace IN(SELECT oid FROM ns))
)
SELECT jsonb_build_object(
 'reader',current_user,'session_role',session_user,'server_version_num',current_setting('server_version_num')::integer,
 'roles',coalesce((SELECT jsonb_agg(jsonb_build_object('role',rolname,'login',rolcanlogin,'superuser',rolsuper,
   'bypass_rls',rolbypassrls,'create_role',rolcreaterole,'create_db',rolcreatedb,'inherit',rolinherit,'replication',rolreplication)
   ORDER BY rolname) FROM roles),'[]'::jsonb),
 'effective_membership',coalesce((SELECT jsonb_agg(jsonb_build_object('role',r.rolname,'member_of',g.rolname,
   'usage',pg_has_role(r.oid,g.oid,'USAGE'),'set',pg_has_role(r.oid,g.oid,'SET')) ORDER BY r.rolname,g.rolname)
   FROM roles r CROSS JOIN pg_roles g WHERE r.oid<>g.oid AND pg_has_role(r.oid,g.oid,'MEMBER')),'[]'::jsonb),
 'role_edges',coalesce((SELECT jsonb_agg(jsonb_build_object('member',pg_get_userbyid(m.member),'role',pg_get_userbyid(m.roleid),
   'admin',m.admin_option,'inherit',m.inherit_option,'set',m.set_option) ORDER BY m.member,m.roleid)
   FROM pg_auth_members m WHERE EXISTS(SELECT FROM roles r WHERE pg_has_role(r.oid,m.member,'MEMBER') OR m.roleid=r.oid)),'[]'::jsonb),
 'default_acl',coalesce((SELECT jsonb_agg(to_jsonb(d) ORDER BY creator,schema,object_type,grantee,privilege) FROM defaults d),'[]'::jsonb),
 'explicit_acl',coalesce((SELECT jsonb_agg(jsonb_build_object('object',object,'kind',kind,'grantor',pg_get_userbyid(grantor),
   'grantee',CASE WHEN grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(grantee) END,'privilege',privilege_type,'grantable',is_grantable)
   ORDER BY kind,object,grantee,privilege_type) FROM acl),'[]'::jsonb),
 'relations',coalesce((SELECT jsonb_agg(jsonb_build_object('object',r.nspname||'.'||r.relname,'kind',r.relkind,
   'owner',pg_get_userbyid(r.relowner),'rls',r.relrowsecurity,'force_rls',r.relforcerowsecurity,
   'view_security_invoker',coalesce('security_invoker=true'=ANY(r.reloptions),false),
   'policy_count',(SELECT count(*) FROM pg_policy p WHERE p.polrelid=r.oid),
   'policy_fingerprint',(SELECT encode(sha256(convert_to(coalesce(string_agg(
    concat_ws('|',p.polname,p.polcmd,p.polpermissive,p.polroles::text,pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)),';' ORDER BY p.polname),''),'UTF8')),'hex') FROM pg_policy p WHERE p.polrelid=r.oid),
   'trigger_fingerprint',(SELECT encode(sha256(convert_to(coalesce(string_agg(pg_get_triggerdef(t.oid),';' ORDER BY t.tgname),''),'UTF8')),'hex') FROM pg_trigger t WHERE t.tgrelid=r.oid AND NOT t.tgisinternal),
   'columns_fingerprint',(SELECT encode(sha256(convert_to(coalesce(string_agg(concat_ws('|',a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated),';' ORDER BY a.attnum),''),'UTF8')),'hex') FROM pg_attribute a WHERE a.attrelid=r.oid AND a.attnum>0 AND NOT a.attisdropped),
   'effective_api',(SELECT coalesce(jsonb_agg(jsonb_build_object('role',a.rolname,
     'schema_usage',has_schema_privilege(a.oid,r.relnamespace,'USAGE'),
     'schema_create',has_schema_privilege(a.oid,r.relnamespace,'CREATE'),
     'select',CASE WHEN r.relkind='S' THEN has_sequence_privilege(a.oid,r.oid,'SELECT') ELSE has_table_privilege(a.oid,r.oid,'SELECT') END,
     'insert',CASE WHEN r.relkind='S' THEN false ELSE has_table_privilege(a.oid,r.oid,'INSERT') END,
     'update',CASE WHEN r.relkind='S' THEN has_sequence_privilege(a.oid,r.oid,'UPDATE') ELSE has_table_privilege(a.oid,r.oid,'UPDATE') END,
     'delete',CASE WHEN r.relkind='S' THEN false ELSE has_table_privilege(a.oid,r.oid,'DELETE') END,
     'sequence_usage',CASE WHEN r.relkind='S' THEN has_sequence_privilege(a.oid,r.oid,'USAGE') ELSE false END,
     'truncate',CASE WHEN r.relkind='S' THEN false ELSE has_table_privilege(a.oid,r.oid,'TRUNCATE') END,
     'references',CASE WHEN r.relkind='S' THEN false ELSE has_table_privilege(a.oid,r.oid,'REFERENCES') END,
     'maintain',CASE WHEN r.relkind='S' OR current_setting('server_version_num')::integer<170000 THEN false ELSE has_table_privilege(a.oid,r.oid,'MAINTAIN') END,
     'column_select',CASE WHEN r.relkind='S' THEN false ELSE has_any_column_privilege(a.oid,r.oid,'SELECT') END,
     'column_insert',CASE WHEN r.relkind='S' THEN false ELSE has_any_column_privilege(a.oid,r.oid,'INSERT') END,
     'column_update',CASE WHEN r.relkind='S' THEN false ELSE has_any_column_privilege(a.oid,r.oid,'UPDATE') END,
     'column_references',CASE WHEN r.relkind='S' THEN false ELSE has_any_column_privilege(a.oid,r.oid,'REFERENCES') END,
     'trigger',CASE WHEN r.relkind='S' THEN false ELSE has_table_privilege(a.oid,r.oid,'TRIGGER') END
     ) ORDER BY a.rolname),'[]'::jsonb) FROM api_roles a))
   ORDER BY r.nspname,r.relname) FROM rel r),'[]'::jsonb),
 'functions',coalesce((SELECT jsonb_agg(jsonb_build_object('object',p.nspname||'.'||p.proname||'('||pg_get_function_identity_arguments(p.oid)||')',
   'owner',pg_get_userbyid(p.proowner),'security_definer',p.prosecdef,
   'fingerprint',encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex'),
   'search_path',coalesce((SELECT c FROM unnest(p.proconfig) c WHERE c LIKE 'search_path=%'),'UNSET'),
   'effective_api',(SELECT coalesce(jsonb_agg(jsonb_build_object('role',a.rolname,'schema_usage',has_schema_privilege(a.oid,p.pronamespace,'USAGE'),
   'execute',has_function_privilege(a.oid,p.oid,'EXECUTE')) ORDER BY a.rolname),'[]'::jsonb) FROM api_roles a))
   ORDER BY p.nspname,p.proname,pg_get_function_identity_arguments(p.oid)) FROM funcs p),'[]'::jsonb)
) AS notification_acl_inventory;
ROLLBACK;
