-- REVIEW ONLY. Restored bare PG16/17 target, separate superuser operator.
-- Run in one explicit transaction after reviewed schema/roles restore and test;
-- no credentials, no activation, no grants to legacy runtime, no data change.
-- Both new role names must be created separately with fresh auth secret only
-- for runtime LOGIN; scope definer is NOLOGIN. Existing owner/writer unchanged.
DO $$
DECLARE runtime_oid oid; definer_oid oid; writer_oid oid; owner_oid oid;
BEGIN
    IF current_setting('wokker.stoplist_direct_install_intent',true)
        IS DISTINCT FROM 'reviewed_off_direct_plan_v1'
        OR current_setting('server_version_num')::integer<160000
        OR current_user<>session_user
        OR NOT EXISTS(SELECT FROM pg_roles WHERE rolname=current_user AND rolsuper)
        OR to_regprocedure('wokker_stoplists_plan.direct_catalog(bigint,boolean)') IS NOT NULL THEN
        RAISE EXCEPTION 'direct plan installer not qualified';
    END IF;
    SELECT oid INTO STRICT runtime_oid FROM pg_roles WHERE rolname='wokker_stoplist_plan_runtime'
        AND rolcanlogin AND NOT (rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication);
    SELECT oid INTO STRICT definer_oid FROM pg_roles WHERE rolname='wokker_stoplist_scope_definer'
        AND NOT (rolcanlogin OR rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication);
    SELECT oid INTO STRICT writer_oid FROM pg_roles WHERE rolname='wokker_stoplist_plan_writer'
        AND NOT (rolcanlogin OR rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication);
    SELECT oid INTO STRICT owner_oid FROM pg_roles WHERE rolname='wokker_stoplist_plan_owner'
        AND NOT (rolcanlogin OR rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole OR rolcreatedb OR rolreplication);
    IF NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='wokker_stoplists_plan' AND c.relname='plan_drafts'
          AND c.relkind='r' AND c.relowner=owner_oid AND n.nspowner=owner_oid
          AND c.relrowsecurity AND c.relforcerowsecurity)
       OR EXISTS(SELECT FROM pg_auth_members WHERE member IN(runtime_oid,definer_oid,writer_oid,owner_oid)
                OR roleid IN(runtime_oid,definer_oid,writer_oid,owner_oid))
       OR EXISTS(SELECT FROM pg_shdepend WHERE refclassid='pg_authid'::regclass
                AND refobjid IN(runtime_oid,definer_oid)) THEN
        RAISE EXCEPTION 'direct plan roles or storage not pristine';
    END IF;
END $$;
-- Narrow SELECT plus one key-column UPDATE solely to permit row locking.
-- Scope definer has no login or membership; fixed body never issues DML.
GRANT USAGE ON SCHEMA public TO wokker_stoplist_scope_definer;
GRANT SELECT(user_id,is_super_admin,is_fired,position,full_name), UPDATE(user_id)
  ON public.users TO wokker_stoplist_scope_definer;
GRANT SELECT(key,name,force_status,sort,territory_manager_id), UPDATE(key)
  ON public.restaurants TO wokker_stoplist_scope_definer;

CREATE FUNCTION wokker_stoplists_plan.direct_catalog(actor bigint, lock_catalog boolean)
RETURNS TABLE(point_key text,point_name text,territory bigint,territory_name text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $scope$
BEGIN
    IF actor IS NULL OR actor=0 OR lock_catalog IS NULL THEN
        RAISE EXCEPTION 'owner scope unavailable' USING ERRCODE='42501';
    END IF;
    PERFORM 1 FROM public.users u WHERE u.user_id=actor AND u.is_super_admin IS TRUE
        AND NOT COALESCE(u.is_fired,FALSE)
        AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость' FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'owner scope unavailable' USING ERRCODE='42501'; END IF;
    IF lock_catalog THEN
        RETURN QUERY SELECT r.key::text,r.name::text,u.user_id::bigint,u.full_name::text
          FROM public.restaurants r LEFT JOIN public.users u
          ON r.territory_manager_id=u.user_id AND NOT COALESCE(u.is_fired,FALSE)
          AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
          WHERE lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
          AND lower(btrim(r.key)) NOT IN ('','office','офис')
          AND lower(btrim(r.name)) NOT IN ('','office','офис')
          ORDER BY r.sort,r.name,r.key LIMIT 501 FOR SHARE OF r;
    ELSE
        RETURN QUERY SELECT r.key::text,r.name::text,u.user_id::bigint,u.full_name::text
          FROM public.restaurants r LEFT JOIN public.users u
          ON r.territory_manager_id=u.user_id AND NOT COALESCE(u.is_fired,FALSE)
          AND lower(btrim(COALESCE(u.position,''))) <> 'тайный гость'
          WHERE lower(btrim(COALESCE(r.force_status,'open'))) IN ('','open')
          AND lower(btrim(r.key)) NOT IN ('','office','офис')
          AND lower(btrim(r.name)) NOT IN ('','office','офис')
          ORDER BY r.sort,r.name,r.key LIMIT 501;
    END IF;
END;
$scope$;
ALTER FUNCTION wokker_stoplists_plan.direct_catalog(bigint,boolean) OWNER TO wokker_stoplist_scope_definer;
REVOKE ALL ON FUNCTION wokker_stoplists_plan.direct_catalog(bigint,boolean) FROM PUBLIC;
DO $$
DECLARE target_oid oid:='wokker_stoplists_plan.direct_catalog(bigint,boolean)'::regprocedure;
BEGIN
    IF EXISTS(SELECT FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a
       WHERE p.oid=target_oid AND a.grantee<>p.proowner) THEN
        RAISE EXCEPTION 'unexpected inherited/default function ACL';
    END IF;
END $$;
GRANT USAGE ON SCHEMA wokker_stoplists_plan TO wokker_stoplist_plan_runtime;
GRANT EXECUTE ON FUNCTION wokker_stoplists_plan.direct_catalog(bigint,boolean) TO wokker_stoplist_plan_runtime;
GRANT wokker_stoplist_plan_writer TO wokker_stoplist_plan_runtime
  WITH ADMIN FALSE, INHERIT FALSE, SET TRUE;
-- Existing production/source owner memberships must NOT be replayed blindly.
-- No grant to wokker_legacy_runtime, no change to legacy runtime or plan rows.
