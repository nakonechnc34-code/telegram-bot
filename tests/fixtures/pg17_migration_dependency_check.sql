-- Return only aggregate dependency count; SQL-body regexp is conservative,
-- not proof about arbitrary dynamic SQL. Production must separately review source.
WITH app AS (SELECT oid FROM pg_namespace WHERE nspname IN ('public','wokker_push_policy','wokker_push_runtime',
'wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')),
obj AS (
 SELECT 'pg_class'::regclass::oid classid,c.oid FROM pg_class c WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_proc'::regclass::oid,p.oid FROM pg_proc p WHERE p.pronamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_type'::regclass::oid,t.oid FROM pg_type t WHERE t.typnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_constraint'::regclass::oid,c.oid FROM pg_constraint c WHERE c.connamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_trigger'::regclass::oid,t.oid FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_attrdef'::regclass::oid,d.oid FROM pg_attrdef d JOIN pg_class c ON c.oid=d.adrelid WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_policy'::regclass::oid,p.oid FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid WHERE c.relnamespace IN(SELECT oid FROM app)
 UNION ALL SELECT 'pg_rewrite'::regclass::oid,r.oid FROM pg_rewrite r JOIN pg_class c ON c.oid=r.ev_class WHERE c.relnamespace IN(SELECT oid FROM app)
)
SELECT
 (SELECT count(*) FROM obj o JOIN pg_depend d ON d.classid=o.classid AND d.objid=o.oid
   CROSS JOIN LATERAL pg_identify_object(d.refclassid,d.refobjid,d.refobjsubid) i
   WHERE i.schema IS NOT NULL AND i.schema NOT LIKE 'pg_%' AND i.schema<>'information_schema'
      AND i.schema NOT IN(SELECT nspname FROM pg_namespace WHERE oid IN(SELECT oid FROM app)))
 +
 (SELECT count(*) FROM pg_proc p WHERE p.pronamespace IN(SELECT oid FROM app)
   AND p.prosrc ~* '(^|[^a-z_])"?(auth|storage|vault|realtime|graphql|graphql_public|cron|supabase_migrations)"?[[:space:]]*\.')
 +
 (SELECT count(*) FROM pg_constraint c JOIN pg_class x ON x.oid=c.conrelid JOIN pg_class y ON y.oid=c.confrelid
   WHERE c.contype='f' AND ((x.relnamespace IN(SELECT oid FROM app))<>(y.relnamespace IN(SELECT oid FROM app))))
 +
 (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_proc p ON p.oid=t.tgfoid
   WHERE NOT t.tgisinternal AND ((c.relnamespace IN(SELECT oid FROM app))<>(p.pronamespace IN(SELECT oid FROM app))));
