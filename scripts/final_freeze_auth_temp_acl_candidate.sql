-- OFF operator candidate: only one protected database's PUBLIC TEMP ACL.
-- Default review is READ ONLY. Apply/rollback require separately approved
-- inventory/role list and explicit mode; no portal/role creation or activation.
-- Required: target_data_dir, target_db_oid, target_system_id,
-- pre_acl, post_acl, role_pin, membership_pin, replacement_pin,
-- replacement_roles JSON array of {"oid":integer,"name":string}.
-- Execute only while all role/ACL writers are frozen, under independent owner
-- approval for exact role list and transition. No credentials in SQL/arguments.
\set ON_ERROR_STOP on
\if :{?mode}
\else
\set mode review
\endif
SELECT :'mode' IN ('apply','rollback') AS change_mode \gset
\if :change_mode
BEGIN ISOLATION LEVEL SERIALIZABLE READ WRITE;
\else
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\endif
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='3s';
SET LOCAL row_security=off;
SELECT set_config('wokker_temp_acl.mode',:'mode',true) AS zzmode,
 set_config('wokker_temp_acl.dir',:'target_data_dir',true) AS zzdir,
 set_config('wokker_temp_acl.oid',:'target_db_oid',true) AS zzoid,
 set_config('wokker_temp_acl.sys',:'target_system_id',true) AS zzsys,
 set_config('wokker_temp_acl.pre',:'pre_acl',true) AS zzpre,
 set_config('wokker_temp_acl.post',:'post_acl',true) AS zzpost,
 set_config('wokker_temp_acl.role',:'role_pin',true) AS zzrole,
 set_config('wokker_temp_acl.membership',:'membership_pin',true) AS zzmem,
 set_config('wokker_temp_acl.replacement',:'replacement_pin',true) AS zzrep,
 set_config('wokker_temp_acl.roles',:'replacement_roles',true) AS zzroles
\gset
DO $guard$
DECLARE
 m text:=current_setting('wokker_temp_acl.mode');
 dir text:=current_setting('wokker_temp_acl.dir');
 oid_pin text:=current_setting('wokker_temp_acl.oid');
 sys_pin text:=current_setting('wokker_temp_acl.sys');
 pre text:=current_setting('wokker_temp_acl.pre');
 post text:=current_setting('wokker_temp_acl.post');
 role_pin text:=current_setting('wokker_temp_acl.role');
 mem_pin text:=current_setting('wokker_temp_acl.membership');
 replacement_pin text:=current_setting('wokker_temp_acl.replacement');
 supplied jsonb:=current_setting('wokker_temp_acl.roles')::jsonb;
 dbid oid;
 dbowner oid;
 acl_now text;
 roles_now text;
 mem_now text;
 supplied_pin text;
 actual_candidates text;
 projected_post text;
 n bigint;
 r record;
BEGIN
 IF m NOT IN ('review','apply','rollback')
 OR current_database()<>'postgres' OR current_setting('server_version_num')::integer<>170012
 OR (current_setting('transaction_read_only')='on')<>(m='review')
 OR current_setting('port')<>'55432' OR inet_server_addr() IS NOT NULL
 OR current_setting('listen_addresses')<>'' OR current_setting('unix_socket_directories')<>'/mnt/wokker-db-secure/socket'
 OR dir !~ '^/mnt/wokker-db-secure/[^[:space:]]+$' OR current_setting('data_directory')<>dir
 OR oid_pin !~ '^[1-9][0-9]{0,9}$' OR sys_pin !~ '^[1-9][0-9]{0,19}$'
 OR (SELECT system_identifier::text FROM pg_control_system()) IS DISTINCT FROM sys_pin
 OR pre !~ '^[0-9a-f]{64}$' OR post !~ '^[0-9a-f]{64}$' OR pre=post
 OR role_pin !~ '^[0-9a-f]{64}$' OR mem_pin !~ '^[0-9a-f]{64}$'
 OR replacement_pin !~ '^[0-9a-f]{64}$'
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_IDENTITY_OR_PARAMETER'; END IF;
 SELECT oid,datdba INTO dbid,dbowner FROM pg_database WHERE datname=current_database();
 IF dbid::text IS DISTINCT FROM oid_pin OR pg_get_userbyid(dbowner)<>current_user
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_DATABASE_OWNER'; END IF;
 IF jsonb_typeof(supplied)<>'array' OR jsonb_array_length(supplied)>10000
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_REPLACEMENT_FORMAT'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(supplied) AS x(v)
 WHERE jsonb_typeof(v)<>'object' OR NOT (v ? 'oid' AND v ? 'name')
 OR (CASE WHEN jsonb_typeof(v)='object' THEN (SELECT count(*) FROM jsonb_object_keys(v)) ELSE 0 END)<>2
 OR jsonb_typeof(v->'oid') NOT IN ('number','string') OR (v->>'oid') !~ '^[1-9][0-9]{0,9})
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_REPLACEMENT_FORMAT'; END IF;
 SELECT count(*) INTO n FROM jsonb_to_recordset(supplied) x(oid oid,name text)
 JOIN pg_roles p ON p.oid=x.oid AND p.rolname=x.name;
 IF n<>jsonb_array_length(supplied)
 OR (SELECT count(DISTINCT x.oid) FROM jsonb_to_recordset(supplied) x(oid oid,name text))<>n
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_REPLACEMENT_IDENTITY'; END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(x.oid,x.name) ORDER BY x.oid)::text,'[]'),'UTF8')),'hex')
 INTO supplied_pin FROM jsonb_to_recordset(supplied) x(oid oid,name text);
 IF supplied_pin IS DISTINCT FROM replacement_pin THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_REPLACEMENT_PIN'; END IF;
 IF m<>'review' THEN PERFORM pg_advisory_xact_lock(814726,991); END IF;
 -- No cooperating role/ACL writer may run during this transaction.
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO roles_now FROM pg_roles;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex')
 INTO mem_now FROM pg_auth_members;
 IF roles_now IS DISTINCT FROM role_pin OR mem_now IS DISTINCT FROM mem_pin
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_ROLE_CATALOG_CHANGED'; END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex')
 INTO acl_now FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.oid=dbid;
 IF acl_now NOT IN (pre,post) THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_UNEXPECTED_ACL'; END IF;
 IF acl_now=pre THEN
  -- Recompute all reachable original non-super roles depending on PUBLIC TEMP.
  WITH base_acl AS (
    SELECT a.* FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.oid=dbid
  ), candidate_roles AS (
    SELECT p.oid,p.rolname FROM pg_roles p WHERE NOT p.rolsuper
    AND (p.rolcanlogin OR EXISTS(SELECT 1 FROM pg_roles l WHERE l.rolcanlogin AND NOT l.rolsuper AND pg_has_role(l.oid,p.oid,'MEMBER')))
    AND has_database_privilege(p.oid,dbid,'TEMP')
    AND NOT (p.oid=dbowner OR pg_has_role(p.oid,dbowner,'USAGE') OR EXISTS(
      SELECT 1 FROM base_acl a WHERE a.grantee<>0 AND a.privilege_type='TEMPORARY'
      AND (a.grantee=p.oid OR pg_has_role(p.oid,a.grantee,'USAGE'))))
  )
  SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
  INTO actual_candidates FROM candidate_roles;
  IF actual_candidates IS DISTINCT FROM replacement_pin THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_CANDIDATE_CHANGED'; END IF;
  SELECT count(*) INTO n FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
  WHERE d.oid=dbid AND a.grantee=0 AND a.privilege_type='TEMPORARY' AND a.grantor=dbowner AND NOT a.is_grantable;
  IF n<>1 OR (SELECT count(*) FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
    WHERE d.oid=dbid AND a.grantee=0 AND a.privilege_type='TEMPORARY')<>1
  THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_PUBLIC_GRANTOR'; END IF;
  WITH proposed AS (
    SELECT a.* FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
    WHERE d.oid=dbid AND NOT(a.grantee=0 AND a.privilege_type='TEMPORARY')
    UNION ALL SELECT dbowner,x.oid,'TEMPORARY',false FROM jsonb_to_recordset(supplied) x(oid oid,name text)
  )
  SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(grantor,grantee,privilege_type,is_grantable)
   ORDER BY grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') INTO projected_post FROM proposed;
  IF projected_post IS DISTINCT FROM post THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_POST_PROJECTION'; END IF;
 END IF;
 IF m='review' THEN
  RAISE NOTICE 'TEMP_ACL_REVIEW_OK state=% roles=% NO_DDL',CASE WHEN acl_now=pre THEN 'PRE' ELSE 'POST' END,jsonb_array_length(supplied);
  RETURN;
 END IF;
 IF m='apply' AND acl_now=post THEN
  RAISE NOTICE 'TEMP_ACL_APPLY_ALREADY_DONE NO_DDL'; RETURN;
 ELSIF m='rollback' AND acl_now=pre THEN
  RAISE NOTICE 'TEMP_ACL_ROLLBACK_ALREADY_DONE NO_DDL'; RETURN;
 END IF;
 IF m='apply' THEN
  FOR r IN SELECT x.name FROM jsonb_to_recordset(supplied) x(oid oid,name text) ORDER BY x.oid LOOP
   EXECUTE format('GRANT TEMP ON DATABASE %I TO %I',current_database(),r.name);
  END LOOP;
  EXECUTE format('REVOKE TEMP ON DATABASE %I FROM PUBLIC',current_database());
 ELSE
  EXECUTE format('GRANT TEMP ON DATABASE %I TO PUBLIC',current_database());
  FOR r IN SELECT x.name FROM jsonb_to_recordset(supplied) x(oid oid,name text) ORDER BY x.oid LOOP
   EXECUTE format('REVOKE TEMP ON DATABASE %I FROM %I',current_database(),r.name);
  END LOOP;
 END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex')
 INTO acl_now FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.oid=dbid;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO roles_now FROM pg_roles;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex')
 INTO mem_now FROM pg_auth_members;
 IF acl_now IS DISTINCT FROM (CASE WHEN m='apply' THEN post ELSE pre END)
 OR roles_now IS DISTINCT FROM role_pin OR mem_now IS DISTINCT FROM mem_pin
 OR EXISTS(SELECT 1 FROM jsonb_to_recordset(supplied) x(oid oid,name text) WHERE NOT has_database_privilege(x.oid,dbid,'TEMP'))
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_POSTCHECK'; END IF;
 RAISE NOTICE 'TEMP_ACL_INTERNAL_CHECK_OK mode=% legacy_roles=%',m,jsonb_array_length(supplied);
END $guard$;
\if :change_mode
COMMIT;
\echo TEMP_ACL_TRANSACTION_COMMITTED
\else
ROLLBACK;
\echo TEMP_ACL_REVIEW_ROLLED_BACK
\endif

 OR jsonb_typeof(v->'name')<>'string')
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_REPLACEMENT_FORMAT'; END IF;
 SELECT count(*) INTO n FROM jsonb_to_recordset(supplied) x(oid oid,name text)
 JOIN pg_roles p ON p.oid=x.oid AND p.rolname=x.name;
 IF n<>jsonb_array_length(supplied)
 OR (SELECT count(DISTINCT x.oid) FROM jsonb_to_recordset(supplied) x(oid oid,name text))<>n
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_REPLACEMENT_IDENTITY'; END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(x.oid,x.name) ORDER BY x.oid)::text,'[]'),'UTF8')),'hex')
 INTO supplied_pin FROM jsonb_to_recordset(supplied) x(oid oid,name text);
 IF supplied_pin IS DISTINCT FROM replacement_pin THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_REPLACEMENT_PIN'; END IF;
 IF m<>'review' THEN PERFORM pg_advisory_xact_lock(814726,991); END IF;
 -- No cooperating role/ACL writer may run during this transaction.
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO roles_now FROM pg_roles;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex')
 INTO mem_now FROM pg_auth_members;
 IF roles_now IS DISTINCT FROM role_pin OR mem_now IS DISTINCT FROM mem_pin
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_ROLE_CATALOG_CHANGED'; END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex')
 INTO acl_now FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.oid=dbid;
 IF acl_now NOT IN (pre,post) THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_UNEXPECTED_ACL'; END IF;
 IF acl_now=pre THEN
  -- Recompute all reachable original non-super roles depending on PUBLIC TEMP.
  WITH base_acl AS (
    SELECT a.* FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.oid=dbid
  ), candidate_roles AS (
    SELECT p.oid,p.rolname FROM pg_roles p WHERE NOT p.rolsuper
    AND (p.rolcanlogin OR EXISTS(SELECT 1 FROM pg_roles l WHERE l.rolcanlogin AND NOT l.rolsuper AND pg_has_role(l.oid,p.oid,'MEMBER')))
    AND has_database_privilege(p.oid,dbid,'TEMP')
    AND NOT (p.oid=dbowner OR pg_has_role(p.oid,dbowner,'USAGE') OR EXISTS(
      SELECT 1 FROM base_acl a WHERE a.grantee<>0 AND a.privilege_type='TEMPORARY'
      AND (a.grantee=p.oid OR pg_has_role(p.oid,a.grantee,'USAGE'))))
  )
  SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
  INTO actual_candidates FROM candidate_roles;
  IF actual_candidates IS DISTINCT FROM replacement_pin THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_CANDIDATE_CHANGED'; END IF;
  SELECT count(*) INTO n FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
  WHERE d.oid=dbid AND a.grantee=0 AND a.privilege_type='TEMPORARY' AND a.grantor=dbowner AND NOT a.is_grantable;
  IF n<>1 OR (SELECT count(*) FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
    WHERE d.oid=dbid AND a.grantee=0 AND a.privilege_type='TEMPORARY')<>1
  THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_PUBLIC_GRANTOR'; END IF;
  WITH proposed AS (
    SELECT a.* FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a
    WHERE d.oid=dbid AND NOT(a.grantee=0 AND a.privilege_type='TEMPORARY')
    UNION ALL SELECT dbowner,x.oid,'TEMPORARY',false FROM jsonb_to_recordset(supplied) x(oid oid,name text)
  )
  SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(grantor,grantee,privilege_type,is_grantable)
   ORDER BY grantor,grantee,privilege_type,is_grantable)::text,'[]'),'UTF8')),'hex') INTO projected_post FROM proposed;
  IF projected_post IS DISTINCT FROM post THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_POST_PROJECTION'; END IF;
 END IF;
 IF m='review' THEN
  RAISE NOTICE 'TEMP_ACL_REVIEW_OK state=% roles=% NO_DDL',CASE WHEN acl_now=pre THEN 'PRE' ELSE 'POST' END,jsonb_array_length(supplied);
  RETURN;
 END IF;
 IF m='apply' AND acl_now=post THEN
  RAISE NOTICE 'TEMP_ACL_APPLY_ALREADY_DONE NO_DDL'; RETURN;
 ELSIF m='rollback' AND acl_now=pre THEN
  RAISE NOTICE 'TEMP_ACL_ROLLBACK_ALREADY_DONE NO_DDL'; RETURN;
 END IF;
 IF m='apply' THEN
  FOR r IN SELECT x.name FROM jsonb_to_recordset(supplied) x(oid oid,name text) ORDER BY x.oid LOOP
   EXECUTE format('GRANT TEMP ON DATABASE %I TO %I',current_database(),r.name);
  END LOOP;
  EXECUTE format('REVOKE TEMP ON DATABASE %I FROM PUBLIC',current_database());
 ELSE
  EXECUTE format('GRANT TEMP ON DATABASE %I TO PUBLIC',current_database());
  FOR r IN SELECT x.name FROM jsonb_to_recordset(supplied) x(oid oid,name text) ORDER BY x.oid LOOP
   EXECUTE format('REVOKE TEMP ON DATABASE %I FROM %I',current_database(),r.name);
  END LOOP;
 END IF;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
 ORDER BY a.grantor,a.grantee,a.privilege_type,a.is_grantable)::text,'[]'),'UTF8')),'hex')
 INTO acl_now FROM pg_database d CROSS JOIN LATERAL aclexplode(coalesce(d.datacl,acldefault('d',d.datdba))) a WHERE d.oid=dbid;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(oid,rolname,rolsuper,rolinherit,
 rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolbypassrls) ORDER BY oid)::text,'[]'),'UTF8')),'hex')
 INTO roles_now FROM pg_roles;
 SELECT encode(sha256(convert_to(coalesce(jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option)
 ORDER BY roleid,member,grantor)::text,'[]'),'UTF8')),'hex')
 INTO mem_now FROM pg_auth_members;
 IF acl_now IS DISTINCT FROM (CASE WHEN m='apply' THEN post ELSE pre END)
 OR roles_now IS DISTINCT FROM role_pin OR mem_now IS DISTINCT FROM mem_pin
 OR EXISTS(SELECT 1 FROM jsonb_to_recordset(supplied) x(oid oid,name text) WHERE NOT has_database_privilege(x.oid,dbid,'TEMP'))
 THEN RAISE EXCEPTION 'TEMP_ACL_HOLD_POSTCHECK'; END IF;
 RAISE NOTICE 'TEMP_ACL_INTERNAL_CHECK_OK mode=% legacy_roles=%',m,jsonb_array_length(supplied);
END $guard$;
\if :change_mode
COMMIT;
\echo TEMP_ACL_TRANSACTION_COMMITTED
\else
ROLLBACK;
\echo TEMP_ACL_REVIEW_ROLLED_BACK
\endif
