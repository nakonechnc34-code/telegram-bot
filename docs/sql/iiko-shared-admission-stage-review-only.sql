-- REVIEW ONLY. Exact staged gate. Separate owner approval required.
-- No passwords, no grant row, no provider activity. Run only on pg16+ exact
-- non-super postgres DB owner; explicit transaction rolls back on any drift.
BEGIN;
DO $$
BEGIN
 IF (SELECT current_user='postgres' AND session_user='postgres'
   AND r.rolcanlogin AND r.rolcreaterole AND NOT r.rolsuper AND d.datdba=r.oid
   AND current_setting('server_version_num')::int>=160000
   FROM pg_roles r JOIN pg_database d ON d.datname=current_database() WHERE r.rolname='postgres') IS DISTINCT FROM TRUE
   OR to_regnamespace('wokker_iiko_admission') IS NOT NULL
   OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN ('wokker_iiko_gate_owner','wokker_iiko_gate_runtime'))
 THEN RAISE EXCEPTION 'stage_unqualified'; END IF;
END $$;
CREATE ROLE wokker_iiko_gate_owner NOLOGIN NOINHERIT;
CREATE ROLE wokker_iiko_gate_runtime NOLOGIN NOINHERIT;
GRANT wokker_iiko_gate_owner TO postgres WITH ADMIN FALSE, INHERIT FALSE, SET TRUE GRANTED BY postgres;
DO $$BEGIN EXECUTE format('GRANT CREATE ON DATABASE %I TO wokker_iiko_gate_owner',current_database()); END $$;
-- REVIEW ONLY. No startup migration or production execution authorized.
-- Roles separately provisioned; owner NOLOGIN, runtime dedicated LOGIN
-- NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS, no memberships.
CREATE SCHEMA wokker_iiko_admission AUTHORIZATION wokker_iiko_gate_owner;
SET ROLE wokker_iiko_gate_owner;
REVOKE ALL ON SCHEMA wokker_iiko_admission FROM PUBLIC;
CREATE TABLE wokker_iiko_admission.account (
 account uuid PRIMARY KEY, revision uuid NOT NULL, active boolean NOT NULL DEFAULT FALSE,
 credential_fingerprint text NOT NULL CHECK(credential_fingerprint ~ '^[0-9a-f]{64}$'),
 cloud_credential_fingerprint text CHECK(cloud_credential_fingerprint ~ '^[0-9a-f]{64}$'),
 cloud_plan_fingerprint text CHECK(cloud_plan_fingerprint ~ '^[0-9a-f]{64}$'),
 cloud_owner_verified boolean NOT NULL DEFAULT FALSE,
 creator_admin_only boolean NOT NULL DEFAULT FALSE,
 company_key_fingerprint text CHECK(company_key_fingerprint ~ '^[0-9a-f]{64}$'),
 roster_credential_fingerprint text CHECK(roster_credential_fingerprint ~ '^[0-9a-f]{64}$'),
 company_key_verified boolean NOT NULL DEFAULT FALSE,
 cloud_reuses_roster_verified boolean NOT NULL DEFAULT FALSE,
 CHECK(NOT cloud_reuses_roster_verified OR (company_key_verified AND cloud_owner_verified)),
 CHECK(NOT company_key_verified OR (company_key_fingerprint IS NOT NULL AND roster_credential_fingerprint IS NOT NULL)),
 CHECK(NOT cloud_owner_verified OR (cloud_credential_fingerprint IS NOT NULL AND cloud_plan_fingerprint IS NOT NULL)),
 owner_verified boolean NOT NULL DEFAULT FALSE,shared_verified boolean NOT NULL DEFAULT FALSE,
 account_seconds integer NOT NULL CHECK(account_seconds BETWEEN 1 AND 300),
 bucket_seconds integer NOT NULL CHECK(bucket_seconds BETWEEN 1 AND 3600),
 lease_seconds integer NOT NULL CHECK(lease_seconds BETWEEN 30 AND 300),
 ledger_limit integer NOT NULL CHECK(ledger_limit BETWEEN 1000 AND 1000000),
 owner uuid,request uuid,lease_until timestamptz,
 observed_at timestamptz NOT NULL DEFAULT '-infinity',
 not_before timestamptz NOT NULL DEFAULT '-infinity',
 held boolean NOT NULL DEFAULT FALSE,
 CHECK((owner IS NULL AND request IS NULL AND lease_until IS NULL)
    OR (owner IS NOT NULL AND request IS NOT NULL AND lease_until IS NOT NULL))
);
CREATE TABLE wokker_iiko_admission.method (
 account uuid REFERENCES wokker_iiko_admission.account(account),
 bucket text NOT NULL, not_before timestamptz NOT NULL DEFAULT '-infinity',
 PRIMARY KEY(account,bucket)
);
CREATE TABLE wokker_iiko_admission.attempt (
 account uuid REFERENCES wokker_iiko_admission.account(account),
 request uuid NOT NULL,owner uuid NOT NULL,lane text NOT NULL,method text NOT NULL,
 state text NOT NULL CHECK(state IN ('claimed','complete','limited','uncertain')),
 limited_recorded boolean NOT NULL DEFAULT FALSE,
 PRIMARY KEY(account,request), UNIQUE(account,owner)
);
ALTER TABLE wokker_iiko_admission.account ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.account FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.method ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.method FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.attempt ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.attempt FORCE ROW LEVEL SECURITY;
CREATE POLICY account_owner ON wokker_iiko_admission.account TO wokker_iiko_gate_owner USING(true) WITH CHECK(true);
CREATE POLICY method_owner ON wokker_iiko_admission.method TO wokker_iiko_gate_owner USING(true) WITH CHECK(true);
CREATE POLICY attempt_owner ON wokker_iiko_admission.attempt TO wokker_iiko_gate_owner USING(true) WITH CHECK(true);
CREATE POLICY account_runtime ON wokker_iiko_admission.account TO wokker_iiko_gate_runtime USING(true) WITH CHECK(true);
CREATE POLICY method_runtime ON wokker_iiko_admission.method TO wokker_iiko_gate_runtime USING(true) WITH CHECK(true);
CREATE POLICY attempt_runtime ON wokker_iiko_admission.attempt TO wokker_iiko_gate_runtime USING(true) WITH CHECK(true);
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_iiko_admission FROM PUBLIC;
-- Remove any host-specific default API-role grants on these new objects only.
DO $$
DECLARE role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
            EXECUTE format('REVOKE ALL ON SCHEMA wokker_iiko_admission FROM %I',role_name);
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA wokker_iiko_admission FROM %I',role_name);
        END IF;
    END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_iiko_admission TO wokker_iiko_gate_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA wokker_iiko_admission TO wokker_iiko_gate_runtime;
GRANT UPDATE(owner,request,lease_until,observed_at,not_before,held) ON wokker_iiko_admission.account TO wokker_iiko_gate_runtime;
GRANT UPDATE(not_before) ON wokker_iiko_admission.method TO wokker_iiko_gate_runtime;
GRANT INSERT ON wokker_iiko_admission.attempt TO wokker_iiko_gate_runtime;
GRANT UPDATE(state,limited_recorded) ON wokker_iiko_admission.attempt TO wokker_iiko_gate_runtime;
RESET ROLE;
-- No grant row, bucket rows, credentials, or activation here. Real grant must
-- be provisioned by owner only after full shared consumer qualification.

SET LOCAL ROLE wokker_iiko_gate_owner;
DO $$
DECLARE fingerprint text;
BEGIN
 SELECT value INTO fingerprint FROM (WITH records AS (
 SELECT 'table' k,t.relname n,t.relname s,jsonb_build_array(t.relkind,pg_get_userbyid(t.relowner),t.relrowsecurity,t.relforcerowsecurity,t.relacl::text) data
 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission' AND t.relkind IN ('r','p','v','m','f','S')
 UNION ALL
 SELECT 'column',t.relname,a.attname,jsonb_build_array(format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated,a.attacl::text,pg_get_expr(d.adbin,d.adrelid))
 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum>0 AND NOT a.attisdropped LEFT JOIN pg_attrdef d ON d.adrelid=t.oid AND d.adnum=a.attnum
 WHERE n.nspname='wokker_iiko_admission' AND t.relkind IN ('r','p','v','m','f','S')
 UNION ALL
 SELECT 'constraint',t.relname,c.conname,jsonb_build_array(pg_get_constraintdef(c.oid,true),c.convalidated)
 FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission'
 UNION ALL
 SELECT 'index',t.relname,i.relname,jsonb_build_array(pg_get_indexdef(i.oid),x.indisvalid,x.indisready)
 FROM pg_index x JOIN pg_class i ON i.oid=x.indexrelid JOIN pg_class t ON t.oid=x.indrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission'
 UNION ALL
 SELECT 'policy',tablename,policyname,jsonb_build_array(roles::text,cmd,permissive,qual,with_check)
 FROM pg_policies WHERE schemaname='wokker_iiko_admission'
 UNION ALL
 SELECT 'schema',n.nspname,n.nspname,jsonb_build_array(pg_get_userbyid(n.nspowner),n.nspacl::text)
 FROM pg_namespace n WHERE n.nspname='wokker_iiko_admission'
 UNION ALL
 SELECT 'function',p.proname,p.oid::text,jsonb_build_array(pg_get_functiondef(p.oid))
 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='wokker_iiko_admission' AND p.prokind IN ('f','p')
 UNION ALL
 SELECT 'trigger',t.relname,g.tgname,jsonb_build_array(pg_get_triggerdef(g.oid),g.tgenabled)
 FROM pg_trigger g JOIN pg_class t ON t.oid=g.tgrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='wokker_iiko_admission' AND NOT g.tgisinternal
)
SELECT encode(sha256(convert_to(COALESCE(jsonb_agg(jsonb_build_array(k,n,s,data) ORDER BY k,n,s),'[]'::jsonb)::text,'UTF8')),'hex') FROM records) AS stage(value);
 EXECUTE format('COMMENT ON SCHEMA wokker_iiko_admission IS %L','wokker-iiko-stage-v1:'||fingerprint);
END $$;
RESET ROLE;
DO $$BEGIN EXECUTE format('REVOKE CREATE ON DATABASE %I FROM wokker_iiko_gate_owner',current_database()); END $$;
REVOKE wokker_iiko_gate_owner FROM postgres GRANTED BY postgres;
-- Both roles have only exact creator ADMIN edge, no old schema creation/data
-- or external callable SECURITY DEFINER rights. Do not waive public defaults.
DO $$
DECLARE r text;
BEGIN
 FOREACH r IN ARRAY ARRAY['wokker_iiko_gate_owner','wokker_iiko_gate_runtime'] LOOP
  IF (SELECT count(*) FROM pg_auth_members m JOIN pg_roles o ON m.roleid=o.oid OR m.member=o.oid
      WHERE o.rolname=r)<>1 OR NOT EXISTS(
      SELECT 1 FROM pg_auth_members m JOIN pg_roles o ON m.roleid=o.oid JOIN pg_roles u ON m.member=u.oid
       WHERE o.rolname=r AND u.rolname='postgres' AND m.admin_option AND NOT m.inherit_option AND NOT m.set_option AND m.grantor=10)
   OR has_database_privilege(r,current_database(),'CREATE')
   OR EXISTS(SELECT 1 FROM pg_namespace n WHERE n.nspname<>'wokker_iiko_admission' AND n.nspname<>'information_schema' AND n.nspname NOT LIKE 'pg_%' AND has_schema_privilege(r,n.oid,'CREATE'))
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname<>'wokker_iiko_admission' AND n.nspname<>'information_schema' AND n.nspname NOT LIKE 'pg_%'
     AND c.relkind IN ('r','p','v','m','f') AND (has_table_privilege(r,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(r,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))
     AND NOT (
                    n.nspname='extensions' AND c.relkind='v'
                    AND c.relname IN ('pg_stat_statements','pg_stat_statements_info')
                    AND NOT has_schema_privilege(r,n.oid,'USAGE,CREATE')
                    AND c.relowner<>(SELECT oid FROM pg_roles WHERE rolname=r)
                    AND EXISTS(SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid=d.refobjid
                        WHERE d.classid='pg_class'::regclass AND d.objid=c.oid AND d.objsubid=0
                          AND d.refclassid='pg_extension'::regclass AND d.refobjsubid=0 AND d.deptype='e'
                          AND e.extname='pg_stat_statements' AND e.extnamespace=n.oid AND e.extowner=c.relowner)
                    AND has_table_privilege(r,c.oid,'SELECT')
                    AND NOT has_table_privilege(r,c.oid,'SELECT WITH GRANT OPTION,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                    AND EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
                        WHERE a.grantee=0 AND a.privilege_type='SELECT' AND NOT a.is_grantable AND a.grantor=c.relowner)
                    AND NOT EXISTS(SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
                        WHERE (a.grantee=0 AND (a.privilege_type<>'SELECT' OR a.is_grantable OR a.grantor<>c.relowner))
                            OR a.grantee=(SELECT oid FROM pg_roles WHERE rolname=r))
                    AND NOT EXISTS(SELECT 1 FROM pg_attribute x
                        WHERE x.attrelid=c.oid AND x.attnum>0 AND NOT x.attisdropped AND COALESCE(cardinality(x.attacl),0)>0)
                  ))
   OR EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname<>'wokker_iiko_admission' AND n.nspname<>'information_schema' AND n.nspname NOT LIKE 'pg_%' AND p.prosecdef AND has_schema_privilege(r,n.oid,'USAGE') AND has_function_privilege(r,p.oid,'EXECUTE'))
  THEN RAISE EXCEPTION 'stage_acl_unqualified'; END IF;
 END LOOP;
END $$;
COMMIT;
