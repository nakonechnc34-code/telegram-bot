-- READ ONLY. Fixed catalog snapshot for the dedicated employee-auth pools.
-- No account rows, credentials, relation contents, or role names are returned
-- to the caller's logs. Internal identity and relation metadata are compared.
WITH me AS (
    SELECT oid, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb,
           rolreplication, rolcanlogin, rolinherit
    FROM pg_catalog.pg_roles WHERE rolname=current_user
), rels AS (
    SELECT c.*,n.nspname
    FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname<>'information_schema' AND left(n.nspname,3)<>'pg_'
      AND c.relkind IN ('r','p','v','m','f','S')
), allowed(name) AS (VALUES ('users'),('web_sessions'),('sales_sessions'),
    ('timesheet_sessions'),('control_sessions'),('wokker_employee_first_login'),
    ('wokker_employee_password_campaign'),('wokker_employee_password_campaign_members'),
    ('wokker_employee_browser_challenge')), known AS (
    SELECT c.* FROM rels c JOIN allowed a ON c.relname=a.name AND c.nspname='public'
), password_triggers AS (
    SELECT t.*,p.proname,p.prosecdef,p.prosrc
    FROM pg_catalog.pg_trigger t
    JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
    JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
    WHERE n.nspname='public' AND c.relname='users' AND NOT t.tgisinternal
      AND (t.tgtype::integer & 16)<>0
      AND (cardinality(t.tgattr::smallint[])=0 OR
           (SELECT attnum FROM pg_catalog.pg_attribute
            WHERE attrelid=c.oid AND attname='password_hash' AND NOT attisdropped)=ANY(t.tgattr::smallint[]))
)
SELECT jsonb_build_object(
    'identity',jsonb_build_array(me.oid::bigint,db.oid::bigint),
    'direct_safe',current_user=session_user AND me.rolcanlogin AND NOT me.rolsuper
       AND NOT me.rolbypassrls AND NOT me.rolcreaterole AND NOT me.rolcreatedb
       AND NOT me.rolreplication AND NOT me.rolinherit,
    'no_memberships',NOT EXISTS(SELECT FROM pg_catalog.pg_auth_members m
                               WHERE m.roleid=me.oid OR m.member=me.oid),
    'schema_safe',current_schemas(false)=ARRAY['public'::name] AND pg_catalog.pg_my_temp_schema()=0
       AND pg_catalog.has_schema_privilege(current_user,'public','USAGE')
       AND NOT pg_catalog.has_database_privilege(current_user,current_database(),'CREATE')
       AND db.datdba<>me.oid
       AND NOT EXISTS(SELECT FROM pg_catalog.pg_namespace n
         WHERE n.nspname<>'information_schema' AND left(n.nspname,3)<>'pg_'
           AND (n.nspowner=me.oid OR pg_catalog.has_schema_privilege(current_user,n.oid,'CREATE'))),
    'outside_relation_access', (SELECT count(*) FROM rels c
       WHERE NOT EXISTS(SELECT FROM known k WHERE k.oid=c.oid)
         AND (c.relowner=me.oid OR CASE WHEN c.relkind='S' THEN
              pg_catalog.has_sequence_privilege(current_user,c.oid,'SELECT,UPDATE,USAGE')
             ELSE pg_catalog.has_table_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
               OR pg_catalog.has_any_column_privilege(current_user,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
               OR CASE WHEN current_setting('server_version_num')::integer>=170000
                    THEN pg_catalog.has_table_privilege(current_user,c.oid,'MAINTAIN') ELSE false END END)),
    'outside_callable_privilege', (SELECT count(*) FROM pg_catalog.pg_proc p
       JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
       WHERE n.nspname<>'information_schema' AND left(n.nspname,3)<>'pg_'
         AND (p.proowner=me.oid OR (p.prosecdef
            AND pg_catalog.has_schema_privilege(current_user,n.oid,'USAGE')
            AND pg_catalog.has_function_privilege(current_user,p.oid,'EXECUTE')))),
    'password_triggers', (SELECT coalesce(jsonb_agg(jsonb_build_object('name',t.tgname,
           'function',t.proname,'enabled',t.tgenabled,'definer',t.prosecdef,'type',t.tgtype,
           'predicate',t.tgqual IS NOT NULL,
           'source_sha256',encode(sha256(convert_to(t.prosrc,'UTF8')),'hex'))),'[]'::jsonb)
       FROM password_triggers t),
    'relations', (SELECT coalesce(jsonb_agg(jsonb_build_object(
        'name',c.relname,'regular',c.relkind='r','owner',c.relowner=me.oid,
        'rls',c.relrowsecurity,'forced_rls',c.relforcerowsecurity,
        'rls_active',pg_catalog.row_security_active(c.oid),
        'nonowner_acl',(SELECT count(*) FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
             WHERE a.grantee<>c.relowner),
        'nonowner_column_acl',(SELECT count(*) FROM pg_catalog.pg_attribute x CROSS JOIN LATERAL aclexplode(x.attacl) a
             WHERE x.attrelid=c.oid AND x.attnum>0 AND NOT x.attisdropped AND a.grantee<>c.relowner),
        'policies',(SELECT count(*) FROM pg_catalog.pg_policy p WHERE p.polrelid=c.oid),
        'sequences',(SELECT count(*) FROM pg_catalog.pg_depend d JOIN pg_catalog.pg_class x ON x.oid=d.objid
                WHERE d.refobjid=c.oid AND d.classid='pg_catalog.pg_class'::regclass
                 AND d.refclassid='pg_catalog.pg_class'::regclass AND x.relkind='S'),
        'grant_option', EXISTS(SELECT FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
                     WHERE a.grantee=me.oid AND a.is_grantable)
             OR EXISTS(SELECT FROM pg_catalog.pg_attribute x CROSS JOIN LATERAL aclexplode(x.attacl) a
                  WHERE x.attrelid=c.oid AND a.grantee=me.oid AND a.is_grantable),
        'table_select',pg_catalog.has_table_privilege(current_user,c.oid,'SELECT'),
        'table_insert',pg_catalog.has_table_privilege(current_user,c.oid,'INSERT'),
        'table_update',pg_catalog.has_table_privilege(current_user,c.oid,'UPDATE'),
        'table_delete',pg_catalog.has_table_privilege(current_user,c.oid,'DELETE'),
        'table_extra',pg_catalog.has_table_privilege(current_user,c.oid,'TRUNCATE,REFERENCES,TRIGGER')
                  OR CASE WHEN current_setting('server_version_num')::integer>=170000
                    THEN pg_catalog.has_table_privilege(current_user,c.oid,'MAINTAIN') ELSE false END,
        'columns',(SELECT coalesce(jsonb_agg(jsonb_build_object(
             'name',x.attname,
             'select',pg_catalog.has_column_privilege(current_user,c.oid,x.attnum,'SELECT'),
             'insert',pg_catalog.has_column_privilege(current_user,c.oid,x.attnum,'INSERT'),
             'update',pg_catalog.has_column_privilege(current_user,c.oid,x.attnum,'UPDATE'),
             'references',pg_catalog.has_column_privilege(current_user,c.oid,x.attnum,'REFERENCES')
          )),'[]'::jsonb) FROM pg_catalog.pg_attribute x
          WHERE x.attrelid=c.oid AND x.attnum>0 AND NOT x.attisdropped)
    )),'[]'::jsonb) FROM known c)
)
FROM me JOIN pg_catalog.pg_database db ON db.datname=current_database();
