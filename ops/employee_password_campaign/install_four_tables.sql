-- OPERATOR ONLY, OFF. Fresh install of 065/067/068 as the verified actual
-- non-super/non-BYPASSRLS runtime owner, after verified backup/restore.
-- On production explicitly SET search_path TO public before this file.
-- No activation, campaign rows, passwords, sessions, grants outside these tables,
-- or changes to default ACLs. If one target already exists, STOP (no repair).
BEGIN;
SET LOCAL statement_timeout = '10s';
SET LOCAL lock_timeout = '1s';

DO $guard$
DECLARE
    runtime_schema text := current_schema();
    target text;
BEGIN
    IF runtime_schema IS NULL OR left(runtime_schema,3)='pg_'
       OR runtime_schema='information_schema'
       OR current_schemas(false) <> ARRAY[runtime_schema::name]
       OR pg_my_temp_schema() <> 0
       OR NOT EXISTS (
           SELECT FROM pg_catalog.pg_roles
           WHERE rolname=current_user AND NOT rolsuper AND NOT rolbypassrls
       )
       OR NOT has_schema_privilege(current_user,runtime_schema,'USAGE')
       OR NOT has_schema_privilege(current_user,runtime_schema,'CREATE')
       OR NOT EXISTS (
           SELECT FROM pg_catalog.pg_class c
           JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname=runtime_schema AND c.relname='users' AND c.relkind='r'
       )
    THEN
        RAISE EXCEPTION 'employee install: invalid runtime role or schema';
    END IF;
    FOREACH target IN ARRAY ARRAY[
        'wokker_employee_first_login','wokker_employee_password_campaign',
        'wokker_employee_password_campaign_members','wokker_employee_browser_challenge'
    ] LOOP
        IF to_regclass(format('%I.%I',runtime_schema,target)) IS NOT NULL THEN
            RAISE EXCEPTION 'employee install: target already exists';
        END IF;
    END LOOP;
END
$guard$;

CREATE TABLE wokker_employee_first_login (
    user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    login text NOT NULL,
    temporary_hash text NOT NULL,
    expires_at timestamptz NOT NULL
);
ALTER TABLE wokker_employee_first_login ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_employee_first_login FROM PUBLIC;

CREATE TABLE wokker_employee_password_campaign (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE wokker_employee_password_campaign_members (
    user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    completed_at timestamptz
);
ALTER TABLE wokker_employee_password_campaign ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_employee_password_campaign_members ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_employee_password_campaign FROM PUBLIC;
REVOKE ALL ON wokker_employee_password_campaign_members FROM PUBLIC;

CREATE TABLE wokker_employee_browser_challenge (
    user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    token_digest text NOT NULL UNIQUE CHECK (length(token_digest)=64),
    state_digest text NOT NULL CHECK (length(state_digest)=64),
    expires_at timestamptz NOT NULL
);
ALTER TABLE wokker_employee_browser_challenge ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_employee_browser_challenge FROM PUBLIC;

-- Supabase's default privileges may grant named Data API roles ALL on NEW
-- public tables even after REVOKE PUBLIC. Revoke only these known roles'
-- grants on these four newly created tables. No default privilege change.
DO $restrict$
DECLARE
    runtime_schema text := current_schema();
    target text;
    actor record;
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'wokker_employee_first_login','wokker_employee_password_campaign',
        'wokker_employee_password_campaign_members','wokker_employee_browser_challenge'
    ] LOOP
        FOR actor IN SELECT oid,rolname FROM pg_catalog.pg_roles
                     WHERE rolname IN ('anon','authenticated','service_role')
        LOOP
            EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE %I.%I FROM %I',
                           runtime_schema,target,actor.rolname);
        END LOOP;
    END LOOP;
END
$restrict$;

-- Fail the entire transaction on unknown inherited grants, owner mismatch,
-- exposed effective table/COLUMN privileges, unexpected policies or sequences.
-- No claim of no Data API exposure until this check succeeds as actual runtime.
DO $verify$
DECLARE
    runtime_schema text := current_schema();
    target text;
    rel oid;
    owner_oid oid := (SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user);
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'wokker_employee_first_login','wokker_employee_password_campaign',
        'wokker_employee_password_campaign_members','wokker_employee_browser_challenge'
    ] LOOP
        rel := to_regclass(format('%I.%I',runtime_schema,target));
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_class c
            WHERE c.oid=rel AND c.relowner=owner_oid AND c.relkind='r'
              AND c.relrowsecurity AND NOT c.relforcerowsecurity
              AND NOT pg_catalog.row_security_active(c.oid)
              AND NOT EXISTS (
                SELECT FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
                WHERE a.grantee<>c.relowner
              )
        ) OR EXISTS (
            SELECT FROM pg_catalog.pg_policy p WHERE p.polrelid=rel
        ) OR EXISTS (
            SELECT FROM pg_catalog.pg_attribute a, LATERAL aclexplode(a.attacl) acl
            WHERE a.attrelid=rel AND a.attnum>0 AND NOT a.attisdropped
              AND acl.grantee<>owner_oid
        ) OR EXISTS (
            SELECT FROM pg_catalog.pg_depend d JOIN pg_catalog.pg_class c ON c.oid=d.objid
            WHERE d.refobjid=rel AND d.classid='pg_catalog.pg_class'::regclass
              AND d.refclassid='pg_catalog.pg_class'::regclass AND c.relkind='S'
        ) OR EXISTS (
            SELECT FROM pg_catalog.pg_roles r
            WHERE r.rolname IN ('anon','authenticated','service_role')
              AND (
                pg_catalog.pg_has_role(r.oid,owner_oid,'MEMBER')
                OR pg_catalog.has_table_privilege(r.oid,rel,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                OR EXISTS (
                    SELECT FROM pg_catalog.pg_attribute a
                    WHERE a.attrelid=rel AND a.attnum>0 AND NOT a.attisdropped
                      AND pg_catalog.has_column_privilege(r.oid,rel,a.attnum,'SELECT,INSERT,UPDATE,REFERENCES')
                )
              )
        )
        THEN
            RAISE EXCEPTION 'employee install: unsafe table ACL, owner, policy or sequence';
        END IF;
        IF current_setting('server_version_num')::integer>=170000 THEN
            IF EXISTS (
                SELECT FROM pg_catalog.pg_roles r
                WHERE r.rolname IN ('anon','authenticated','service_role')
                  AND pg_catalog.has_table_privilege(r.oid,rel,'MAINTAIN')
            ) THEN
                RAISE EXCEPTION 'employee install: unsafe MAINTAIN privilege';
            END IF;
        END IF;
    END LOOP;
END
$verify$;
COMMIT;
