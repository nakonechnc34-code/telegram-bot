-- SYNTHETIC metadata only. Canonical ACLs of seven allowlisted feature roles,
-- excluding implicit owner privileges, cloud roles, PUBLIC and new primary runtime.
WITH roles AS (
 SELECT oid,rolname FROM pg_roles WHERE rolname IN
 ('wokker_push_news_definer','wokker_push_news_sender','wokker_stoplist_plan_owner','wokker_stoplist_plan_writer',
 'wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier')
), ns AS (
 SELECT * FROM pg_namespace WHERE nspname IN ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan',
 'wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')
), grants AS (
 SELECT format('GRANT %s ON SCHEMA %I TO %I%s;',a.privilege_type,n.nspname,r.rolname,
                    CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END) AS statement
 FROM ns n CROSS JOIN LATERAL aclexplode(n.nspacl) a JOIN roles r ON r.oid=a.grantee WHERE a.grantee<>n.nspowner
 UNION ALL
 SELECT format('GRANT %s ON %s %I.%I TO %I%s;',a.privilege_type,CASE WHEN c.relkind='S' THEN 'SEQUENCE' ELSE 'TABLE' END,
      n.nspname,c.relname,r.rolname,CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END)
 FROM ns n JOIN pg_class c ON c.relnamespace=n.oid CROSS JOIN LATERAL aclexplode(c.relacl) a JOIN roles r ON r.oid=a.grantee
 WHERE c.relkind IN ('r','p','v','m','S','f') AND a.grantee<>c.relowner
 UNION ALL
 SELECT format('GRANT %s (%I) ON TABLE %I.%I TO %I%s;',a.privilege_type,col.attname,n.nspname,c.relname,r.rolname,
      CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END)
 FROM ns n JOIN pg_class c ON c.relnamespace=n.oid JOIN pg_attribute col ON col.attrelid=c.oid
 CROSS JOIN LATERAL aclexplode(col.attacl) a JOIN roles r ON r.oid=a.grantee
 WHERE col.attnum>0 AND NOT col.attisdropped AND a.grantee<>c.relowner
 UNION ALL
 SELECT format('GRANT %s ON FUNCTION %I.%I(%s) TO %I%s;',a.privilege_type,n.nspname,p.proname,
      pg_get_function_identity_arguments(p.oid),r.rolname,CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END)
 FROM ns n JOIN pg_proc p ON p.pronamespace=n.oid CROSS JOIN LATERAL aclexplode(p.proacl) a JOIN roles r ON r.oid=a.grantee
 WHERE a.grantee<>p.proowner AND p.prokind='f'
 UNION ALL
 SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I %s GRANT %s ON %s TO %I%s;',u.rolname,
      CASE WHEN d.defaclnamespace=0 THEN '' ELSE format('IN SCHEMA %I',n.nspname) END,
      a.privilege_type,CASE d.defaclobjtype WHEN 'r' THEN 'TABLES' WHEN 'S' THEN 'SEQUENCES' WHEN 'f' THEN 'FUNCTIONS' END,
      r.rolname,CASE WHEN a.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END)
 FROM pg_default_acl d JOIN pg_roles u ON u.oid=d.defaclrole LEFT JOIN ns n ON n.oid=d.defaclnamespace
 CROSS JOIN LATERAL aclexplode(d.defaclacl) a JOIN roles r ON r.oid=a.grantee
 WHERE (d.defaclnamespace=0 OR n.oid IS NOT NULL) AND a.grantee<>d.defaclrole AND d.defaclobjtype IN ('r','S','f')
)
SELECT DISTINCT statement FROM grants ORDER BY statement;
