-- Catalog-only migration manifest. Run locally in an owner-approved source
-- session with psql -X -qAt -v ON_ERROR_STOP=1. No business rows, role passwords
-- or raw function/default/comment expressions are returned. Keep output private.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='30s';
WITH app_names(name) AS (VALUES ('public'),('wokker_push_policy'),('wokker_push_runtime'),('wokker_stoplists_plan'),('wokker_vendor_reviews'),('wokker_yandex_acl'),('wokker_yandex_collector'),('wokker_yandex_health'),('wokker_yandex_ratings')),
managed_names(name) AS (VALUES ('auth'),('extensions'),('graphql'),('graphql_public'),('pgbouncer'),('realtime'),('storage'),('supabase_migrations'),('vault')),
all_ns AS (SELECT n.*,CASE WHEN nspname IN(SELECT name FROM app_names) THEN 'app' WHEN nspname IN(SELECT name FROM managed_names) THEN 'managed' ELSE 'unexpected' END category FROM pg_namespace n WHERE left(nspname,3)<>'pg_' AND nspname<>'information_schema'),
ns AS (SELECT * FROM all_ns WHERE category='app'),
rel AS (SELECT c.*,n.nspname FROM pg_class c JOIN ns n ON n.oid=c.relnamespace),
proc AS (SELECT p.*,n.nspname FROM pg_proc p JOIN ns n ON n.oid=p.pronamespace),
typ AS (SELECT t.* FROM pg_type t JOIN ns n ON n.oid=t.typnamespace),
constraints AS (SELECT c.*,n.nspname FROM pg_constraint c JOIN ns n ON n.oid=c.connamespace),
indexes AS (SELECT i.*,c.relname AS name,c.nspname,pg_get_userbyid(c.relowner) AS owner FROM pg_index i JOIN rel c ON c.oid=i.indexrelid),
columns AS (SELECT a.attrelid::bigint AS table_oid,a.attnum AS num,a.attname AS name,a.atttypid::bigint AS type_oid,format_type(a.atttypid,a.atttypmod) AS type_display,a.attnotnull AS notnull,a.attidentity AS identity,a.attgenerated AS generated,a.attcollation::bigint AS collation_oid,d.oid::bigint AS default_oid,CASE WHEN d.oid IS NOT NULL THEN encode(sha256(convert_to(pg_get_expr(d.adbin,d.adrelid),'UTF8')),'hex') END AS default_hash,a.attacl IS NOT NULL AS acl_explicit FROM pg_attribute a JOIN rel c ON c.oid=a.attrelid LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE c.relkind='r' AND a.attnum>0 AND NOT a.attisdropped),
sequences AS (SELECT c.oid::bigint AS oid,c.relname AS name,c.nspname AS schema,pg_get_userbyid(c.relowner) AS owner,c.relacl IS NOT NULL AS acl_explicit,s.seqtypid::bigint AS type_oid,s.seqstart AS start,s.seqincrement AS increment,s.seqmax AS maximum,s.seqmin AS minimum,s.seqcache AS cache,s.seqcycle AS cycle,
 (SELECT jsonb_agg(jsonb_build_object('type',d.deptype,'table_oid',d.refobjid::bigint,'column_num',d.refobjsubid) ORDER BY d.refobjid,d.refobjsubid) FROM pg_depend d JOIN rel t ON t.oid=d.refobjid AND t.relkind='r' WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.refclassid='pg_class'::regclass AND d.refobjsubid>0 AND d.deptype IN ('a','i')) AS owned_by
 FROM rel c JOIN pg_sequence s ON s.seqrelid=c.oid WHERE c.relkind='S'),
routines AS (SELECT p.oid::bigint AS oid,p.proname AS name,p.nspname AS schema,pg_get_userbyid(p.proowner) AS owner,p.prokind AS kind,p.prosecdef AS security_definer,p.proacl IS NOT NULL AS acl_explicit,p.proargmodes IS NOT NULL AS nontrivial_modes,
 pg_get_function_identity_arguments(p.oid) AS identity_args,oidvectortypes(p.proargtypes) AS type_args,
 coalesce((SELECT jsonb_agg(jsonb_build_object('schema',n.nspname,'name',t.typname,'type_display',format_type(t.oid,NULL),'row_relation',t.typrelid::bigint,'element_schema',en.nspname,'element_name',e.typname,'element_row_relation',e.typrelid::bigint) ORDER BY x.ord)
   FROM unnest(p.proargtypes) WITH ORDINALITY x(oid,ord) JOIN pg_type t ON t.oid=x.oid JOIN pg_namespace n ON n.oid=t.typnamespace LEFT JOIN pg_type e ON e.oid=t.typelem AND t.typelem<>0 LEFT JOIN pg_namespace en ON en.oid=e.typnamespace),'[]'::jsonb) AS input_types,
 encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex') AS definition_hash,
 encode(sha256(convert_to(coalesce(p.proconfig::text,''),'UTF8')),'hex') AS config_hash,
 EXISTS(SELECT 1 FROM unnest(p.proconfig) x WHERE x IN ('search_path=pg_catalog','search_path=pg_catalog, pg_temp')) AS locked_search_path
 FROM proc p WHERE p.prokind='f'),
triggers AS (SELECT t.oid::bigint AS oid,t.tgname AS name,t.tgrelid::bigint AS table_oid,t.tgfoid::bigint AS function_oid,t.tgenabled AS enabled,encode(sha256(convert_to(pg_get_triggerdef(t.oid),'UTF8')),'hex') AS definition_hash FROM pg_trigger t JOIN rel c ON c.oid=t.tgrelid WHERE NOT t.tgisinternal),
policies AS (SELECT p.oid::bigint AS oid,p.polname AS name,p.polrelid::bigint AS table_oid,p.polcmd AS command,p.polpermissive AS permissive,ARRAY(SELECT CASE WHEN x=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x) END FROM unnest(p.polroles) x ORDER BY 1) AS roles,
 encode(sha256(convert_to(coalesce(pg_get_expr(p.polqual,p.polrelid),''),'UTF8')),'hex') AS using_hash,
 encode(sha256(convert_to(coalesce(pg_get_expr(p.polwithcheck,p.polrelid),''),'UTF8')),'hex') AS check_hash FROM pg_policy p JOIN rel c ON c.oid=p.polrelid),
comments AS (SELECT d.classoid::bigint AS classoid,d.objoid::bigint AS objoid,d.objsubid,encode(sha256(convert_to(d.description,'UTF8')),'hex') AS description_hash FROM pg_description d WHERE (d.classoid='pg_namespace'::regclass AND d.objoid IN(SELECT oid FROM ns)) OR (d.classoid='pg_class'::regclass AND d.objoid IN(SELECT oid FROM rel)) OR (d.classoid='pg_proc'::regclass AND d.objoid IN(SELECT oid FROM proc)) OR (d.classoid='pg_constraint'::regclass AND d.objoid IN(SELECT oid FROM constraints)) OR (d.classoid='pg_type'::regclass AND d.objoid IN(SELECT oid FROM typ))),
defaults AS (SELECT d.oid::bigint AS oid,pg_get_userbyid(d.defaclrole) AS owner,n.nspname AS schema,d.defaclobjtype AS object_type FROM pg_default_acl d LEFT JOIN ns n ON n.oid=d.defaclnamespace WHERE d.defaclnamespace=0 OR n.oid IS NOT NULL),
acl_raw AS (
 SELECT 'schema' AS kind,n.oid AS object_oid,0 AS subid,n.nspowner AS own,x.grantor,x.grantee,x.privilege_type,x.is_grantable FROM ns n CROSS JOIN LATERAL aclexplode(n.nspacl) x
 UNION ALL SELECT CASE WHEN c.relkind='S' THEN 'sequence' ELSE 'table' END,c.oid,0,c.relowner,x.grantor,x.grantee,x.privilege_type,x.is_grantable FROM rel c CROSS JOIN LATERAL aclexplode(c.relacl) x WHERE c.relkind IN('r','S')
 UNION ALL SELECT 'column',c.oid,a.attnum,c.relowner,x.grantor,x.grantee,x.privilege_type,x.is_grantable FROM rel c JOIN pg_attribute a ON a.attrelid=c.oid CROSS JOIN LATERAL aclexplode(a.attacl) x WHERE c.relkind='r' AND a.attnum>0 AND NOT a.attisdropped
 UNION ALL SELECT 'function',p.oid,0,p.proowner,x.grantor,x.grantee,x.privilege_type,x.is_grantable FROM proc p CROSS JOIN LATERAL aclexplode(p.proacl) x WHERE p.prokind='f'
 UNION ALL SELECT 'default',d.oid,0,d.defaclrole,x.grantor,x.grantee,x.privilege_type,x.is_grantable FROM pg_default_acl d JOIN defaults a ON a.oid=d.oid::bigint CROSS JOIN LATERAL aclexplode(d.defaclacl) x
),
acl AS (SELECT kind,object_oid::bigint AS object_oid,subid,pg_get_userbyid(own) AS owner,pg_get_userbyid(grantor) AS grantor,CASE WHEN grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(grantee) END AS grantee,privilege_type AS privilege,is_grantable AS grantable FROM acl_raw),
owner_acl_bad AS (
 SELECT count(*) n FROM (
  SELECT n.nspowner AS owner,n.nspacl AS acl,acldefault('n',n.nspowner) AS def FROM ns n WHERE n.nspacl IS NOT NULL
  UNION ALL SELECT c.relowner,c.relacl,acldefault(CASE WHEN c.relkind='S' THEN 'S'::"char" ELSE 'r'::"char" END,c.relowner) FROM rel c WHERE c.relkind IN('r','S') AND c.relacl IS NOT NULL
  UNION ALL SELECT p.proowner,p.proacl,acldefault('f',p.proowner) FROM proc p WHERE p.proacl IS NOT NULL
 ) a WHERE EXISTS(SELECT privilege_type FROM aclexplode(a.def) x WHERE x.grantee=a.owner EXCEPT SELECT privilege_type FROM aclexplode(a.acl) x WHERE x.grantee=a.owner)
),
role_names AS (SELECT unnest(ARRAY['postgres','pg_database_owner','wokker_push_news_definer','wokker_push_news_sender','wokker_stoplist_plan_owner','wokker_stoplist_plan_writer','wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier','anon','authenticated','service_role','supabase_admin']) AS name),
roles AS (SELECT rolname AS name,rolcanlogin AS login,rolinherit AS inherit,rolsuper AS superuser,rolcreaterole AS createrole,rolcreatedb AS createdb,rolreplication AS replication,rolbypassrls AS bypassrls FROM pg_roles WHERE rolname IN(SELECT name FROM role_names)),
memberships AS (SELECT pg_get_userbyid(m.roleid) AS role,pg_get_userbyid(m.member) AS member,pg_get_userbyid(m.grantor) AS grantor,m.admin_option,m.inherit_option,m.set_option FROM pg_auth_members m WHERE pg_get_userbyid(m.roleid) IN(SELECT name FROM role_names WHERE name LIKE 'wokker\_%') OR pg_get_userbyid(m.member) IN(SELECT name FROM role_names WHERE name LIKE 'wokker\_%')),
dep AS (SELECT count(*) n FROM pg_depend d CROSS JOIN LATERAL pg_identify_object(d.classid,d.objid,d.objsubid) a CROSS JOIN LATERAL pg_identify_object(d.refclassid,d.refobjid,d.refobjsubid) b JOIN all_ns na ON na.nspname=a.schema JOIN all_ns nb ON nb.nspname=b.schema WHERE na.category<>nb.category AND (na.category='app' OR nb.category='app')),
unsupported AS (SELECT jsonb_build_object(
 'relation_kinds',(SELECT count(*) FROM rel WHERE relkind NOT IN('r','S','i')),
 'partitioned',(SELECT count(*) FROM rel WHERE relispartition),
 'routine_kinds',(SELECT count(*) FROM proc WHERE prokind<>'f'),
 'standalone_types',(SELECT count(*) FROM typ WHERE typrelid=0 AND typelem=0),
 'constraint_kinds',(SELECT count(*) FROM constraints WHERE contype NOT IN('c','f','p','u')),
 'generated_columns',(SELECT count(*) FROM columns WHERE generated<>''),
 'trigger_modes',(SELECT count(*) FROM triggers WHERE enabled<>'O'),
 'rules',(SELECT count(*) FROM pg_rewrite WHERE ev_class IN(SELECT oid FROM rel)),
 'extended_stats',(SELECT count(*) FROM pg_statistic_ext WHERE stxnamespace IN(SELECT oid FROM ns)),
 'collations',(SELECT count(*) FROM pg_collation WHERE collnamespace IN(SELECT oid FROM ns)),
 'operators',(SELECT count(*) FROM pg_operator WHERE oprnamespace IN(SELECT oid FROM ns)),
 'operator_classes',(SELECT count(*) FROM pg_opclass WHERE opcnamespace IN(SELECT oid FROM ns)),
 'operator_families',(SELECT count(*) FROM pg_opfamily WHERE opfnamespace IN(SELECT oid FROM ns)),
 'casts',(SELECT count(*) FROM pg_cast WHERE castsource IN(SELECT oid FROM typ) OR casttarget IN(SELECT oid FROM typ)),
 'publication_relations',(SELECT count(*) FROM pg_publication_rel WHERE prrelid IN(SELECT oid FROM rel)),
 'publication_namespaces',(SELECT count(*) FROM pg_publication_namespace WHERE pnnspid IN(SELECT oid FROM ns)),
 'app_extensions',(SELECT count(*) FROM pg_extension WHERE extnamespace IN(SELECT oid FROM ns)),
 'large_objects',(SELECT count(*) FROM pg_largeobject_metadata),
 'foreign_servers',(SELECT count(*) FROM pg_foreign_server),
 'user_mappings',(SELECT count(*) FROM pg_user_mapping),
 'cron',(SELECT count(*) FROM pg_extension WHERE extname='pg_cron'),
 'security_labels',(SELECT count(*) FROM pg_seclabel s WHERE (s.classoid='pg_class'::regclass AND s.objoid IN(SELECT oid FROM rel)) OR (s.classoid='pg_proc'::regclass AND s.objoid IN(SELECT oid FROM proc)) OR (s.classoid='pg_namespace'::regclass AND s.objoid IN(SELECT oid FROM ns))),
 'cross_app_managed',(SELECT n FROM dep),
 'owner_acl_missing',(SELECT n FROM owner_acl_bad)
 ) obj)
SELECT jsonb_build_object(
 'format',1,
 'database',(SELECT jsonb_build_object('name',datname,'server_version_num',current_setting('server_version_num')::integer,'encoding',pg_encoding_to_char(encoding),'locale_provider',datlocprovider,'locale',datlocale,'collation_version',datcollversion,'actual_collation_version',pg_database_collation_actual_version(oid),'size_bytes',pg_database_size(datname)) FROM pg_database WHERE datname=current_database()),
 'namespaces',(SELECT jsonb_agg(jsonb_build_object('oid',oid::bigint,'name',nspname,'owner',pg_get_userbyid(nspowner),'category',category,'acl_explicit',nspacl IS NOT NULL) ORDER BY nspname) FROM all_ns),
 'tables',(SELECT coalesce(jsonb_agg(jsonb_build_object('oid',oid::bigint,'schema',nspname,'name',relname,'owner',pg_get_userbyid(relowner),'rls',relrowsecurity,'force_rls',relforcerowsecurity,'persistence',relpersistence,'acl_explicit',relacl IS NOT NULL) ORDER BY nspname,relname),'[]'::jsonb) FROM rel WHERE relkind='r'),
 'columns',(SELECT coalesce(jsonb_agg(to_jsonb(columns) ORDER BY table_oid,num),'[]'::jsonb) FROM columns),
 'sequences',(SELECT coalesce(jsonb_agg(to_jsonb(sequences) ORDER BY schema,name),'[]'::jsonb) FROM sequences),
 'routines',(SELECT coalesce(jsonb_agg(to_jsonb(routines) ORDER BY schema,name,oid),'[]'::jsonb) FROM routines),
 'indexes',(SELECT coalesce(jsonb_agg(jsonb_build_object('oid',indexrelid::bigint,'schema',nspname,'name',name,'owner',owner,'table_oid',indrelid::bigint,'unique',indisunique,'valid',indisvalid,'ready',indisready,'constraint_oid',(SELECT min(c.oid::bigint) FROM constraints c WHERE c.conindid=indexrelid AND c.contype IN('p','u')),'definition_hash',encode(sha256(convert_to(pg_get_indexdef(indexrelid),'UTF8')),'hex')) ORDER BY nspname,name),'[]'::jsonb) FROM indexes),
 'constraints',(SELECT coalesce(jsonb_agg(jsonb_build_object('oid',oid::bigint,'schema',nspname,'name',conname,'table_oid',conrelid::bigint,'kind',contype,'validated',convalidated,'referenced_table_oid',confrelid::bigint,'definition_hash',encode(sha256(convert_to(pg_get_constraintdef(oid),'UTF8')),'hex')) ORDER BY nspname,conrelid,conname),'[]'::jsonb) FROM constraints),
 'triggers',(SELECT coalesce(jsonb_agg(to_jsonb(triggers) ORDER BY table_oid,name),'[]'::jsonb) FROM triggers),
 'policies',(SELECT coalesce(jsonb_agg(to_jsonb(policies) ORDER BY table_oid,name),'[]'::jsonb) FROM policies),
 'comments',(SELECT coalesce(jsonb_agg(to_jsonb(comments) ORDER BY classoid,objoid,objsubid),'[]'::jsonb) FROM comments),
 'default_acls',(SELECT coalesce(jsonb_agg(to_jsonb(defaults) ORDER BY oid),'[]'::jsonb) FROM defaults),
 'acl',(SELECT coalesce(jsonb_agg(to_jsonb(acl) ORDER BY kind,object_oid,subid,grantor,grantee,privilege),'[]'::jsonb) FROM acl),
 'roles',(SELECT coalesce(jsonb_agg(to_jsonb(roles) ORDER BY name),'[]'::jsonb) FROM roles),
 'memberships',(SELECT coalesce(jsonb_agg(to_jsonb(memberships) ORDER BY role,member,grantor),'[]'::jsonb) FROM memberships),
 'unsupported',(SELECT obj FROM unsupported),
 'extensions',(SELECT coalesce(jsonb_agg(jsonb_build_object('name',e.extname,'version',e.extversion,'schema',n.nspname) ORDER BY e.extname),'[]'::jsonb) FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace)
) AS migration_manifest;
ROLLBACK;
