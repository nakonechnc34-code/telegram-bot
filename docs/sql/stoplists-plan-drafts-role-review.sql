-- REVIEW ONLY: independent provisioning, OFF; never startup or automatic migration.
-- Requires explicit transaction + reviewed installer and target application's
-- actual session_user. Do not copy production data or enable runtime here.
-- Both role names must already exist as NOLOGIN NOINHERIT NOBYPASSRLS
-- NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION, with no parent memberships.
-- Operator must be authorised to SET owner and grant writer (PG16+).
DO $$
DECLARE
    app_name text := current_setting('wokker.stoplist_app_role',true);
    role_row record;
BEGIN
    IF current_setting('wokker.stoplist_install_intent',true) IS DISTINCT FROM 'reviewed_off_plan_v1'
       OR current_setting('server_version_num')::integer < 160000
       OR app_name IS NULL OR app_name = '' OR app_name = session_user
       OR app_name IN ('anon','authenticated','service_role','wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')
       OR to_regnamespace('wokker_stoplists_plan') IS NOT NULL
       OR to_regclass('public.stoplists_plan_drafts') IS NOT NULL THEN
        RAISE EXCEPTION 'scope or existing storage requires review';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=app_name AND rolcanlogin AND NOT rolsuper) THEN
        RAISE EXCEPTION 'application identity not qualified';
    END IF;
    FOR role_row IN SELECT * FROM pg_roles WHERE rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer') LOOP
        IF role_row.rolsuper OR role_row.rolbypassrls OR role_row.rolcanlogin OR role_row.rolinherit OR role_row.rolcreaterole OR role_row.rolcreatedb OR role_row.rolreplication
           OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=role_row.oid) THEN
            RAISE EXCEPTION 'feature role not qualified';
        END IF;
    END LOOP;
    IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')) <> 2 THEN
        RAISE EXCEPTION 'feature roles must be separately provisioned';
    END IF;
    -- The role must not acquire access to any legacy rows or schema creation
    -- through PUBLIC grants. This does not alter any existing ACL.
    IF has_schema_privilege('wokker_stoplist_plan_writer','public','CREATE')
       OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f') AND
            (has_table_privilege('wokker_stoplist_plan_writer',c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
             OR has_any_column_privilege('wokker_stoplist_plan_writer',c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
       OR EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
          WHERE n.nspname='public' AND p.prosecdef AND has_function_privilege('wokker_stoplist_plan_writer',p.oid,'EXECUTE')) THEN
        RAISE EXCEPTION 'unexpected legacy access';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       WHERE r.rolname IN ('wokker_stoplist_plan_owner','wokker_stoplist_plan_writer')
       AND m.member <> (SELECT oid FROM pg_roles WHERE rolname=session_user)) THEN
        RAISE EXCEPTION 'unexpected existing feature-role members';
    END IF;
    -- Only newly provisioned owner receives temporary database CREATE.
    IF has_database_privilege('wokker_stoplist_plan_owner',current_database(),'CREATE')
       OR has_database_privilege('wokker_stoplist_plan_writer',current_database(),'CREATE') THEN
        RAISE EXCEPTION 'unexpected database CREATE';
    END IF;
    EXECUTE format('GRANT CREATE ON DATABASE %I TO wokker_stoplist_plan_owner',current_database());
END $$;

SET LOCAL ROLE wokker_stoplist_plan_owner;
CREATE SCHEMA wokker_stoplists_plan;
REVOKE ALL ON SCHEMA wokker_stoplists_plan FROM PUBLIC;
CREATE TABLE wokker_stoplists_plan.plan_drafts (
    id uuid PRIMARY KEY,
    owner_user_id bigint NOT NULL,
    revision integer NOT NULL CHECK (revision BETWEEN 1 AND 2147483647),
    plan jsonb NOT NULL CHECK (jsonb_typeof(plan) = 'object'),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX stoplists_plan_owner_updated_idx
    ON wokker_stoplists_plan.plan_drafts(owner_user_id,updated_at DESC);
ALTER TABLE wokker_stoplists_plan.plan_drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_stoplists_plan.plan_drafts FORCE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_stoplists_plan.plan_drafts FROM PUBLIC;
DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=r) THEN
            EXECUTE format('REVOKE ALL ON SCHEMA wokker_stoplists_plan FROM %I',r);
            EXECUTE format('REVOKE ALL ON TABLE wokker_stoplists_plan.plan_drafts FROM %I',r);
        END IF;
    END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_stoplists_plan TO wokker_stoplist_plan_writer;
GRANT SELECT ON wokker_stoplists_plan.plan_drafts TO wokker_stoplist_plan_writer;
GRANT INSERT (id,owner_user_id,revision,plan) ON wokker_stoplists_plan.plan_drafts TO wokker_stoplist_plan_writer;
GRANT UPDATE (revision,plan,updated_at) ON wokker_stoplists_plan.plan_drafts TO wokker_stoplist_plan_writer;
-- Portal's authenticated actor is set only by server after current owner check.
-- This is role/context defence-in-depth, not a Supabase per-user login.
CREATE POLICY plan_select_actor ON wokker_stoplists_plan.plan_drafts
    FOR SELECT TO wokker_stoplist_plan_writer
    USING (owner_user_id = NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint);
CREATE POLICY plan_insert_actor ON wokker_stoplists_plan.plan_drafts
    FOR INSERT TO wokker_stoplist_plan_writer
    WITH CHECK (owner_user_id = NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint);
CREATE POLICY plan_update_actor ON wokker_stoplists_plan.plan_drafts
    FOR UPDATE TO wokker_stoplist_plan_writer
    USING (owner_user_id = NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint)
    WITH CHECK (owner_user_id = NULLIF(current_setting('wokker.stoplists_actor',true),'')::bigint);
RESET ROLE;

DO $$
DECLARE
    app_name text := current_setting('wokker.stoplist_app_role',true);
    owner_oid oid := 'wokker_stoplist_plan_owner'::regrole;
    writer_oid oid := 'wokker_stoplist_plan_writer'::regrole;
    target_oid oid;
BEGIN
    -- A non-super independent operator intentionally lacks USAGE in this
    -- private schema; catalogue-only lookup must not require target ACL.
    SELECT c.oid INTO STRICT target_oid FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='wokker_stoplists_plan' AND c.relname='plan_drafts' AND c.relkind='r';
    EXECUTE format('REVOKE CREATE ON DATABASE %I FROM wokker_stoplist_plan_owner',current_database());
    EXECUTE format('GRANT wokker_stoplist_plan_writer TO %I WITH ADMIN FALSE, INHERIT FALSE, SET TRUE',app_name);
    IF has_database_privilege(owner_oid,current_database(),'CREATE')
       OR has_database_privilege(writer_oid,current_database(),'CREATE')
       OR NOT EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles u ON u.oid=m.member
            WHERE m.roleid=writer_oid AND u.rolname=app_name AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option)
       OR EXISTS (
          SELECT 1 FROM pg_class c CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
          WHERE c.oid=target_oid AND (a.grantee NOT IN (owner_oid,writer_oid) OR (a.grantee=writer_oid AND (a.privilege_type<>'SELECT' OR a.is_grantable))))
       OR EXISTS (
          SELECT 1 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl,acldefault('n',n.nspowner))) a
          WHERE n.nspname='wokker_stoplists_plan' AND (a.grantee NOT IN (owner_oid,writer_oid) OR (a.grantee=writer_oid AND (a.privilege_type<>'USAGE' OR a.is_grantable))))
       OR EXISTS (
          SELECT 1 FROM pg_attribute c CROSS JOIN LATERAL aclexplode(c.attacl) a
          WHERE c.attrelid=target_oid AND (a.grantee<>writer_oid OR a.is_grantable OR
             NOT ((a.privilege_type='INSERT' AND c.attname IN ('id','owner_user_id','revision','plan'))
              OR (a.privilege_type='UPDATE' AND c.attname IN ('revision','plan','updated_at')))))
       OR NOT EXISTS (SELECT 1 FROM pg_class WHERE oid=target_oid AND relowner=owner_oid AND relrowsecurity AND relforcerowsecurity)
       OR (SELECT count(*) FROM pg_policy WHERE polrelid=target_oid AND polroles=ARRAY[writer_oid] AND polpermissive)<>3 THEN
       RAISE EXCEPTION 'stop-list storage ACL/RLS postcondition failed';
    END IF;
END $$;
