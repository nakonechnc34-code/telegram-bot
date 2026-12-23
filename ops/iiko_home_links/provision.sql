-- Explicit independent migration candidate. Not auto-startup; no flag changes.
-- Operator reviews actual backend current_user, then fills only the role literal
-- below and runs AS the preexisting, approved NOLOGIN storage owner.
BEGIN;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
SET LOCAL search_path=pg_catalog,pg_temp;
SET LOCAL wokker.review_runtime_role = 'REPLACE_WITH_VERIFIED_RUNTIME_ROLE';
DO $migration$
DECLARE
 runtime_name text:=current_setting('wokker.review_runtime_role',true);
 runtime_oid oid; owner_oid oid;
 actual_schema oid; actual_table oid; expected_table oid; actual_fn oid;
 role_row record;
 definition constant text:=$ddl$(
    approval_id uuid PRIMARY KEY,
    actor_uid bigint NOT NULL CHECK (actor_uid > 0),
    base_digest text NOT NULL CHECK (base_digest ~ '^[0-9a-f]{64}$'),
    point_key text NOT NULL CHECK (length(point_key) BETWEEN 1 AND 200),
    organization_id uuid NOT NULL,
    staff_id bigint NOT NULL CHECK (staff_id > 0),
    remote_id uuid NOT NULL,
    code_digest text NOT NULL CHECK (code_digest ~ '^[0-9a-f]{64}$'),
    source_checked_at timestamptz NOT NULL,
    approved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    effective_from date NOT NULL,
    expires_on date NOT NULL,
    CHECK(expires_on BETWEEN effective_from AND effective_from + 89),
    CHECK((source_checked_at AT TIME ZONE 'Europe/Moscow')::date=effective_from),
    UNIQUE(base_digest,staff_id),
    UNIQUE(base_digest,remote_id)
)$ddl$;
 body constant text:=$fn$BEGIN
    RAISE EXCEPTION 'immutable reconciliation audit';
END;$fn$;
 a text; b text;
BEGIN
 SELECT * INTO role_row FROM pg_roles WHERE rolname=current_user;
 IF NOT FOUND OR role_row.rolcanlogin OR role_row.rolsuper OR role_row.rolbypassrls
       OR role_row.rolcreaterole OR role_row.rolcreatedb OR role_row.rolreplication
       OR role_row.rolname IN ('postgres','anon','authenticated','service_role','authenticator')
       OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member=role_row.oid)
       OR EXISTS (SELECT 1 FROM pg_roles pr WHERE pr.rolcanlogin AND NOT pr.rolsuper
                    AND pr.rolname<>session_user AND pg_has_role(pr.oid,role_row.oid,'MEMBER'))
       OR EXISTS (SELECT 1 FROM pg_roles pr WHERE pr.rolname IN ('anon','authenticated','service_role','authenticator')
                       AND pg_has_role(pr.oid,role_row.oid,'MEMBER'))
 THEN RAISE EXCEPTION 'approved separate restricted NOLOGIN owner required'; END IF;
 owner_oid:=role_row.oid;
 SELECT * INTO role_row FROM pg_roles WHERE rolname=runtime_name;
 IF NOT FOUND OR NOT role_row.rolcanlogin OR role_row.rolsuper OR role_row.rolbypassrls
      OR role_row.rolcreaterole OR role_row.rolcreatedb OR role_row.rolreplication
      OR role_row.oid=owner_oid OR runtime_name IN ('postgres','anon','authenticated','service_role','authenticator')
      OR EXISTS(SELECT 1 FROM pg_auth_members WHERE member=role_row.oid OR roleid=role_row.oid)
      OR has_database_privilege(role_row.oid,current_database(),'CREATE')
 THEN RAISE EXCEPTION 'dedicated nonprivileged runtime role required'; END IF;
 runtime_oid:=role_row.oid;
 PERFORM pg_advisory_xact_lock(764251504);
 SELECT oid INTO actual_schema FROM pg_namespace WHERE nspname='wokker_review_private';
 IF actual_schema IS NULL THEN
   CREATE SCHEMA wokker_review_private;
   EXECUTE 'CREATE TABLE wokker_review_private.roster_link_review '||definition;
   CREATE INDEX roster_link_point_lookup ON wokker_review_private.roster_link_review(base_digest,point_key,staff_id);
   EXECUTE 'CREATE FUNCTION wokker_review_private.reject_link_change() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS '||quote_literal(body);
   CREATE TRIGGER roster_link_immutable BEFORE UPDATE OR DELETE ON wokker_review_private.roster_link_review
     FOR EACH ROW EXECUTE FUNCTION wokker_review_private.reject_link_change();
   CREATE TRIGGER roster_link_no_truncate BEFORE TRUNCATE ON wokker_review_private.roster_link_review
     FOR EACH STATEMENT EXECUTE FUNCTION wokker_review_private.reject_link_change();
   REVOKE ALL ON SCHEMA wokker_review_private FROM PUBLIC;
   REVOKE ALL ON TABLE wokker_review_private.roster_link_review FROM PUBLIC;
   REVOKE ALL ON FUNCTION wokker_review_private.reject_link_change() FROM PUBLIC;
   ALTER TABLE wokker_review_private.roster_link_review ENABLE ROW LEVEL SECURITY;
   ALTER TABLE wokker_review_private.roster_link_review FORCE ROW LEVEL SECURITY;
   EXECUTE format('GRANT USAGE ON SCHEMA wokker_review_private TO %I',runtime_name);
   EXECUTE format('GRANT SELECT, INSERT ON TABLE wokker_review_private.roster_link_review TO %I',runtime_name);
   EXECUTE format('CREATE POLICY roster_link_read ON wokker_review_private.roster_link_review FOR SELECT TO %I USING (true)',runtime_name);
   EXECUTE format('CREATE POLICY roster_link_insert ON wokker_review_private.roster_link_review FOR INSERT TO %I WITH CHECK (true)',runtime_name);
 END IF;

 SELECT oid INTO actual_schema FROM pg_namespace
  WHERE nspname='wokker_review_private' AND nspowner=owner_oid;
 SELECT oid INTO actual_table FROM pg_class WHERE relnamespace=actual_schema AND relname='roster_link_review'
  AND relowner=owner_oid AND relkind='r' AND relpersistence='p' AND relrowsecurity AND relforcerowsecurity
  AND NOT relispartition AND reloptions IS NULL;
 SELECT p.oid INTO actual_fn FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang
  WHERE p.pronamespace=actual_schema AND p.proname='reject_link_change' AND p.pronargs=0
   AND p.proowner=owner_oid AND NOT p.prosecdef AND p.prorettype='trigger'::regtype
   AND l.lanname='plpgsql' AND p.prosrc=body AND p.proconfig=ARRAY['search_path=pg_catalog'];
 IF actual_table IS NULL OR actual_fn IS NULL OR actual_schema IS NULL
    OR (SELECT count(*) FROM pg_class WHERE relnamespace=actual_schema)<>5
    OR (SELECT count(*) FROM pg_proc WHERE pronamespace=actual_schema)<>1
 THEN RAISE EXCEPTION 'private reconciliation definition or owner drift'; END IF;
 -- No concurrent table mutation while verifying the installed definition.
 LOCK TABLE wokker_review_private.roster_link_review IN ACCESS EXCLUSIVE MODE;

 -- Independently create canonical metadata in this transaction's temp schema.
 -- No copy of existing rows; no permanent comparison objects.
 EXECUTE 'CREATE TEMP TABLE wokker_link_review_expected '||definition||' ON COMMIT DROP';
 CREATE INDEX ON pg_temp.wokker_link_review_expected(base_digest,point_key,staff_id);
 expected_table:='pg_temp.wokker_link_review_expected'::regclass;
 SELECT coalesce(jsonb_agg(x ORDER BY x.attnum),'[]')::text INTO a FROM (
   SELECT attnum,attname,atttypid,atttypmod,attnotnull,attidentity,attgenerated,attcollation,attacl,
          pg_get_expr(d.adbin,d.adrelid) AS default_expr
     FROM pg_attribute t LEFT JOIN pg_attrdef d ON d.adrelid=t.attrelid AND d.adnum=t.attnum
    WHERE t.attrelid=actual_table AND attnum>0 AND NOT attisdropped) x;
 SELECT coalesce(jsonb_agg(x ORDER BY x.attnum),'[]')::text INTO b FROM (
   SELECT attnum,attname,atttypid,atttypmod,attnotnull,attidentity,attgenerated,attcollation,attacl,
          pg_get_expr(d.adbin,d.adrelid) AS default_expr
     FROM pg_attribute t LEFT JOIN pg_attrdef d ON d.adrelid=t.attrelid AND d.adnum=t.attnum
    WHERE t.attrelid=expected_table AND attnum>0 AND NOT attisdropped) x;
 IF a IS DISTINCT FROM b OR EXISTS(SELECT 1 FROM pg_attribute WHERE attrelid=actual_table AND attisdropped)
 THEN RAISE EXCEPTION 'private reconciliation column drift'; END IF;

 SELECT coalesce(jsonb_agg(x ORDER BY x.def),'[]')::text INTO a FROM (
   SELECT convalidated,condeferrable,condeferred,pg_get_constraintdef(oid) AS def
   FROM pg_constraint WHERE conrelid=actual_table) x;
 SELECT coalesce(jsonb_agg(x ORDER BY x.def),'[]')::text INTO b FROM (
   SELECT convalidated,condeferrable,condeferred,pg_get_constraintdef(oid) AS def
   FROM pg_constraint WHERE conrelid=expected_table) x;
 IF a IS DISTINCT FROM b THEN RAISE EXCEPTION 'private reconciliation constraint drift'; END IF;

 SELECT coalesce(jsonb_agg(x ORDER BY x.indkey::text),'[]')::text INTO a FROM (
   SELECT i.indkey,i.indclass,i.indcollation,i.indoption,i.indnkeyatts,i.indnatts,i.indisunique,
          i.indisprimary,i.indisvalid,i.indisready,i.indislive,i.indimmediate,c.relam,
          (i.indpred IS NULL) AS plain,(i.indexprs IS NULL) AS direct
   FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
   WHERE indrelid=actual_table) x;
 SELECT coalesce(jsonb_agg(x ORDER BY x.indkey::text),'[]')::text INTO b FROM (
   SELECT i.indkey,i.indclass,i.indcollation,i.indoption,i.indnkeyatts,i.indnatts,i.indisunique,
          i.indisprimary,i.indisvalid,i.indisready,i.indislive,i.indimmediate,c.relam,
          (i.indpred IS NULL) AS plain,(i.indexprs IS NULL) AS direct
   FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
   WHERE indrelid=expected_table) x;
 IF a IS DISTINCT FROM b OR NOT EXISTS(
  SELECT 1 FROM pg_class c JOIN pg_index i ON i.indexrelid=c.oid
  WHERE c.relnamespace=actual_schema AND c.relname='roster_link_point_lookup' AND i.indrelid=actual_table
    AND i.indkey='3 4 6'::int2vector)
 THEN RAISE EXCEPTION 'private reconciliation index drift'; END IF;

 IF (SELECT count(*) FROM pg_trigger WHERE tgrelid=actual_table)<>2
   OR NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid=actual_table AND tgname='roster_link_immutable'
     AND tgfoid=actual_fn AND tgtype=27 AND tgenabled='O' AND NOT tgisinternal AND tgnargs=0 AND tgqual IS NULL)
   OR NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid=actual_table AND tgname='roster_link_no_truncate'
     AND tgfoid=actual_fn AND tgtype=34 AND tgenabled='O' AND NOT tgisinternal AND tgnargs=0 AND tgqual IS NULL)
   OR EXISTS(SELECT 1 FROM pg_rewrite WHERE ev_class=actual_table)
 THEN RAISE EXCEPTION 'private reconciliation trigger/rule drift'; END IF;

 IF (SELECT count(*) FROM pg_policy WHERE polrelid=actual_table)<>2
    OR NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=actual_table AND polname='roster_link_read'
        AND polcmd='r' AND polpermissive AND polroles=ARRAY[runtime_oid] AND pg_get_expr(polqual,polrelid)='true' AND polwithcheck IS NULL)
    OR NOT EXISTS (SELECT 1 FROM pg_policy WHERE polrelid=actual_table AND polname='roster_link_insert'
        AND polcmd='a' AND polpermissive AND polroles=ARRAY[runtime_oid] AND pg_get_expr(polwithcheck,polrelid)='true' AND polqual IS NULL)
 THEN RAISE EXCEPTION 'private reconciliation policy drift'; END IF;

 IF EXISTS(SELECT 1 FROM pg_namespace n,LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) x
    WHERE n.oid=actual_schema AND (x.grantee NOT IN(owner_oid,runtime_oid)
      OR (x.grantee=runtime_oid AND (x.privilege_type<>'USAGE' OR x.is_grantable))))
    OR EXISTS(SELECT 1 FROM pg_class c,LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x
    WHERE c.oid=actual_table AND (x.grantee NOT IN(owner_oid,runtime_oid)
      OR (x.grantee=runtime_oid AND (x.privilege_type NOT IN('SELECT','INSERT') OR x.is_grantable))))
    OR EXISTS(SELECT 1 FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
    WHERE p.oid=actual_fn AND x.grantee<>owner_oid)
    OR NOT has_schema_privilege(runtime_oid,actual_schema,'USAGE')
    OR has_schema_privilege(runtime_oid,actual_schema,'CREATE')
    OR NOT has_table_privilege(runtime_oid,actual_table,'SELECT')
    OR NOT has_table_privilege(runtime_oid,actual_table,'INSERT')
    OR EXISTS(SELECT 1 FROM unnest(ARRAY['UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER']) priv
          WHERE has_table_privilege(runtime_oid,actual_table,priv))
    OR EXISTS(SELECT 1 FROM pg_roles p WHERE p.rolname IN ('anon','authenticated','service_role','authenticator')
          AND (has_schema_privilege(p.oid,actual_schema,'USAGE') OR
               has_table_privilege(p.oid,actual_table,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')))
 THEN RAISE EXCEPTION 'private reconciliation ACL drift'; END IF;
 DROP TABLE pg_temp.wokker_link_review_expected;
END $migration$;
COMMIT;
