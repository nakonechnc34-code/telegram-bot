-- Explicit separate guard-only migration, after the unchanged #547 private table.
-- Run on the authorized DB as approved operator able to grant exact columns
-- and transfer helper ownership to the pre-provisioned NOLOGIN verifier.
-- Fill only these two role literals. No role creation/passwords/flags.
BEGIN;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='2s';
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL wokker.review_runtime_role='REPLACE_WITH_VERIFIED_RUNTIME_ROLE';
SET LOCAL wokker.review_verifier_role='REPLACE_WITH_APPROVED_NOLOGIN_VERIFIER';
DO $provision$
DECLARE
 runtime_name text:=current_setting('wokker.review_runtime_role');
 verifier_name text:=current_setting('wokker.review_verifier_role');
 runtime_oid oid; verifier_oid oid; storage_oid oid; acl_schema oid; guard_oid oid; public_oid oid;
 r record;
 body text:=$guard$
DECLARE
 number text;
 ids bigint[];
BEGIN
 -- SECURITY DEFINER changes current_user, not session_user. Bind challenge
 -- to the exact provisioned LOGIN principal, including direct helper calls.
 IF session_user <> __RUNTIME_ROLE_LITERAL__ OR NOT EXISTS(
      SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=session_user
       AND r.rolcanlogin AND NOT r.rolsuper AND NOT r.rolbypassrls
       AND NOT r.rolcreaterole AND NOT r.rolcreatedb AND NOT r.rolreplication
       AND NOT EXISTS(SELECT 1 FROM pg_catalog.pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)
       AND NOT pg_catalog.has_database_privilege(r.oid,pg_catalog.current_database(),'CREATE')
       AND NOT EXISTS(SELECT 1 FROM pg_catalog.pg_database d WHERE d.datname=pg_catalog.current_database() AND d.datdba=r.oid)
 ) THEN RETURN; END IF;
 IF pg_catalog.current_setting('transaction_isolation')<>'serializable'
    OR pg_catalog.current_setting('transaction_read_only')<>'off'
    OR p_actor IS NULL OR p_actor<1 OR p_staff IS NULL OR p_staff<1
    OR p_session IS NULL OR p_session !~ '^[a-f0-9]{64}$'
    OR p_point IS NULL OR char_length(p_point) NOT BETWEEN 1 AND 200
 THEN RETURN; END IF;
 -- Explicit actual account + session, not a supplied role claim. Locks hold
 -- through caller's one immutable approval INSERT and commit.
 PERFORM 1 FROM public.users u JOIN public.web_sessions s ON s.user_id=u.user_id
  WHERE u.user_id=p_actor AND s.token=p_session
    AND s.last_used_at>pg_catalog.clock_timestamp()-interval '30 days'
    AND u.is_super_admin IS TRUE AND u.is_fired IS FALSE
    AND lower(btrim(regexp_replace(coalesce(u.position,''),'[[:space:]]+',' ','g')))
      NOT IN ('тайный гость','специалист по стандартам')
    AND NOT EXISTS(SELECT 1 FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
  FOR SHARE OF u,s;
 IF NOT FOUND THEN RETURN; END IF;
 PERFORM 1 FROM public.restaurants r WHERE r.key=p_point
   AND lower(btrim(coalesce(r.force_status,'open'))) IN ('','open')
   AND lower(btrim(r.key)) NOT IN ('','office','офис')
   AND lower(btrim(r.name)) NOT IN ('','office','офис')
  FOR SHARE OF r;
 IF NOT FOUND THEN RETURN; END IF;
 SELECT btrim(u.personnel_number) INTO number FROM public.users u
  WHERE u.user_id=p_staff AND u.restaurant_key=p_point
   AND NOT coalesce(u.is_fired,false) AND NOT coalesce(u.office_employee,false)
   AND u.full_name IS NOT NULL AND btrim(u.full_name)<>''
   AND lower(btrim(regexp_replace(coalesce(u.position,''),'[[:space:]]+',' ','g')))
       NOT IN ('','тайный гость','специалист по стандартам')
   AND NOT EXISTS(SELECT 1 FROM public.control_guest_identity_history g WHERE g.user_id=u.user_id)
  FOR SHARE OF u;
 IF NOT FOUND OR number IS NULL OR char_length(number) NOT BETWEEN 1 AND 50 THEN
   RETURN QUERY SELECT false,NULL::text; RETURN;
 END IF;
 -- Serializable predicate prevents a concurrent duplicate from changing the
 -- proven identity without invalidating this database transaction.
 SELECT array_agg(d.user_id) INTO ids FROM (
    SELECT u.user_id FROM public.users u
     WHERE btrim(u.personnel_number)=number AND NOT coalesce(u.is_fired,false)
     ORDER BY u.user_id LIMIT 2 FOR SHARE OF u
 ) d;
 IF ids IS DISTINCT FROM ARRAY[p_staff]::bigint[] THEN
   RETURN QUERY SELECT false,NULL::text; RETURN;
 END IF;
 RETURN QUERY SELECT true,number;
END;
$guard$;
BEGIN
 SELECT * INTO r FROM pg_roles WHERE rolname=runtime_name;
 IF NOT FOUND OR NOT r.rolcanlogin OR r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication
   OR r.rolname IN ('postgres','anon','authenticated','service_role','authenticator')
   OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid OR m.roleid=r.oid)
   OR has_database_privilege(r.oid,current_database(),'CREATE')
   OR EXISTS(SELECT 1 FROM pg_database d WHERE d.datname=current_database() AND d.datdba=r.oid)
 THEN RAISE EXCEPTION 'approved dedicated runtime required'; END IF;
 runtime_oid:=r.oid;
 body:=replace(body,'__RUNTIME_ROLE_LITERAL__',quote_literal(runtime_name));
 SELECT * INTO r FROM pg_roles WHERE rolname=verifier_name;
 IF NOT FOUND OR r.rolcanlogin OR r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication
   OR r.oid=runtime_oid OR r.rolname IN ('postgres','anon','authenticated','service_role','authenticator')
   OR EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid)
   OR EXISTS(SELECT 1 FROM pg_roles p WHERE p.rolcanlogin AND NOT p.rolsuper AND p.rolname<>session_user
              AND pg_has_role(p.oid,r.oid,'MEMBER'))
   OR EXISTS(SELECT 1 FROM pg_roles p WHERE p.rolname IN ('anon','authenticated','service_role','authenticator')
              AND pg_has_role(p.oid,r.oid,'MEMBER'))
   OR has_database_privilege(r.oid,current_database(),'CREATE')
   OR EXISTS(SELECT 1 FROM pg_database d WHERE d.datname=current_database() AND d.datdba=r.oid)
 THEN RAISE EXCEPTION 'separate approved restricted NOLOGIN verifier required'; END IF;
 verifier_oid:=r.oid;
 SELECT c.relowner INTO storage_oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='wokker_review_private' AND c.relname='roster_link_review'
   AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity;
 IF storage_oid IS NULL OR storage_oid IN (runtime_oid,verifier_oid)
 THEN RAISE EXCEPTION 'verified private schema from independent #547 required'; END IF;
 -- Neither runtime nor verifier may reach general public relations except
 -- exact column grants below. Do not repair unexpectedly broad grants.
 SELECT oid INTO public_oid FROM pg_namespace WHERE nspname='public';
 IF public_oid IS NULL OR has_schema_privilege(verifier_oid,public_oid,'CREATE')
    OR has_schema_privilege(runtime_oid,public_oid,'CREATE')
    OR EXISTS(SELECT 1 FROM pg_class c WHERE c.relnamespace=public_oid AND c.relkind IN ('r','p','v','m','f')
       AND (has_any_column_privilege(runtime_oid,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
       OR has_table_privilege(runtime_oid,c.oid,'DELETE,TRUNCATE,TRIGGER')))
 THEN RAISE EXCEPTION 'runtime must not reach public business data'; END IF;
 PERFORM pg_advisory_xact_lock(764251505);
 SELECT n.oid INTO acl_schema FROM pg_namespace n WHERE n.nspname='wokker_review_acl';
 IF acl_schema IS NULL THEN
   EXECUTE format('CREATE SCHEMA wokker_review_acl AUTHORIZATION %I',verifier_name);
   REVOKE ALL ON SCHEMA wokker_review_acl FROM PUBLIC;
   EXECUTE format('GRANT USAGE ON SCHEMA public TO %I',verifier_name);
   EXECUTE format('GRANT SELECT(user_id,position,is_super_admin,is_fired,office_employee,restaurant_key,full_name,personnel_number), UPDATE(user_id) ON public.users TO %I',verifier_name);
   EXECUTE format('GRANT SELECT(token,user_id,last_used_at), UPDATE(user_id) ON public.web_sessions TO %I',verifier_name);
   EXECUTE format('GRANT SELECT(key,name,force_status), UPDATE(key) ON public.restaurants TO %I',verifier_name);
   EXECUTE format('GRANT SELECT(user_id) ON public.control_guest_identity_history TO %I',verifier_name);
   EXECUTE 'CREATE FUNCTION wokker_review_acl.guard_approval(p_actor bigint,p_session text,p_point text,p_staff bigint)
     RETURNS TABLE(eligible boolean, exact_code text) LANGUAGE plpgsql SECURITY DEFINER
     SET search_path=pg_catalog AS '||quote_literal(body);
   EXECUTE format('ALTER FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) OWNER TO %I',verifier_name);
   REVOKE ALL ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) FROM PUBLIC;
   EXECUTE format('GRANT USAGE ON SCHEMA wokker_review_acl TO %I',runtime_name);
   EXECUTE format('GRANT EXECUTE ON FUNCTION wokker_review_acl.guard_approval(bigint,text,text,bigint) TO %I',runtime_name);
 END IF;
 SELECT n.oid INTO acl_schema FROM pg_namespace n WHERE n.nspname='wokker_review_acl' AND n.nspowner=verifier_oid;
 SELECT p.oid INTO guard_oid FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang
 WHERE p.pronamespace=acl_schema AND p.proname='guard_approval' AND p.proowner=verifier_oid
  AND p.proargtypes='20 25 25 20'::oidvector AND p.prosecdef AND p.proretset
  AND p.prosrc=body AND l.lanname='plpgsql' AND p.proconfig=ARRAY['search_path=pg_catalog']
  AND p.proargnames=ARRAY['p_actor','p_session','p_point','p_staff','eligible','exact_code']
  AND p.proallargtypes=ARRAY[20,25,25,20,16,25]::oid[];
 IF acl_schema IS NULL OR guard_oid IS NULL OR
    (SELECT count(*) FROM pg_proc WHERE pronamespace=acl_schema)<>1 OR
    EXISTS(SELECT 1 FROM pg_class WHERE relnamespace=acl_schema)
 THEN RAISE EXCEPTION 'guard owner/definition drift'; END IF;
 IF NOT has_schema_privilege(runtime_oid,acl_schema,'USAGE') OR has_schema_privilege(runtime_oid,acl_schema,'CREATE')
    OR NOT has_function_privilege(runtime_oid,guard_oid,'EXECUTE')
    OR EXISTS(SELECT 1 FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) x
              WHERE n.oid=acl_schema AND x.grantee<>verifier_oid
               AND (x.grantee<>runtime_oid OR x.privilege_type<>'USAGE' OR x.is_grantable))
    OR EXISTS(SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
              WHERE p.oid=guard_oid AND x.grantee<>verifier_oid
               AND (x.grantee<>runtime_oid OR x.privilege_type<>'EXECUTE' OR x.is_grantable))
 THEN RAISE EXCEPTION 'guard grants drift'; END IF;
 -- Verify exact verifier column privilege matrix, including inherited rights.
 IF EXISTS(
    SELECT 1 FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
    WHERE c.relnamespace=public_oid AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
      AND (has_column_privilege(verifier_oid,c.oid,a.attnum,'SELECT') IS DISTINCT FROM
           CASE c.relname
             WHEN 'users' THEN a.attname IN ('user_id','position','is_super_admin','is_fired','office_employee','restaurant_key','full_name','personnel_number')
             WHEN 'web_sessions' THEN a.attname IN ('token','user_id','last_used_at')
             WHEN 'restaurants' THEN a.attname IN ('key','name','force_status')
             WHEN 'control_guest_identity_history' THEN a.attname='user_id'
             ELSE false END
       OR has_column_privilege(verifier_oid,c.oid,a.attnum,'UPDATE') IS DISTINCT FROM
           ((c.relname IN ('users','web_sessions') AND a.attname='user_id') OR(c.relname='restaurants' AND a.attname='key'))
       OR has_column_privilege(verifier_oid,c.oid,a.attnum,'INSERT,REFERENCES'))
 ) OR EXISTS(SELECT 1 FROM pg_class c WHERE c.relnamespace=public_oid AND c.relkind IN ('r','p','v','m','f')
                AND has_table_privilege(verifier_oid,c.oid,'DELETE,TRUNCATE,TRIGGER'))
 THEN RAISE EXCEPTION 'guard verifier core privilege drift'; END IF;
END;
$provision$;
COMMIT;
