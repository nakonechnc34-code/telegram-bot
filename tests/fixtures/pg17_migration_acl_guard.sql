-- Reject unreviewed grantees/grant options before synthetic ACL normalization.
WITH ns AS (SELECT * FROM pg_namespace WHERE nspname IN ('public','wokker_push_policy','wokker_push_runtime','wokker_stoplists_plan',
'wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')),
a AS (
 SELECT n.nspowner AS own,x.grantee,x.is_grantable FROM ns n CROSS JOIN LATERAL aclexplode(n.nspacl) x
 UNION ALL SELECT c.relowner,x.grantee,x.is_grantable FROM ns n JOIN pg_class c ON c.relnamespace=n.oid CROSS JOIN LATERAL aclexplode(c.relacl) x
 UNION ALL SELECT c.relowner,x.grantee,x.is_grantable FROM ns n JOIN pg_class c ON c.relnamespace=n.oid
 JOIN pg_attribute t ON t.attrelid=c.oid CROSS JOIN LATERAL aclexplode(t.attacl) x
 UNION ALL SELECT p.proowner,x.grantee,x.is_grantable FROM ns n JOIN pg_proc p ON p.pronamespace=n.oid CROSS JOIN LATERAL aclexplode(p.proacl) x
 UNION ALL SELECT d.defaclrole,x.grantee,x.is_grantable FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) x
 WHERE d.defaclnamespace=0 OR d.defaclnamespace IN(SELECT oid FROM ns)
)
SELECT count(*) FROM a LEFT JOIN pg_roles r ON r.oid=a.grantee
WHERE grantee<>own AND (is_grantable OR grantee<>0 AND r.rolname NOT IN
 ('anon','authenticated','service_role','wokker_app_owner','wokker_push_news_definer','wokker_push_news_sender',
 'wokker_stoplist_plan_owner','wokker_stoplist_plan_writer','wokker_yandex_runtime','wokker_yandex_storage','wokker_yandex_verifier'));
