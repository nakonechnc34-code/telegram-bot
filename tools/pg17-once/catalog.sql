-- Projection of #912 by logical identity (OIDs differ after pg_restore).
-- Only a digest leaves the process. Quiesce writes/DDL including nextval.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL statement_timeout = '60s';
WITH ns AS (
  SELECT * FROM pg_namespace WHERE nspname = ANY(string_to_array(:'scope', ','))
), rel AS (
  SELECT c.*, c.oid::regclass::text AS label FROM pg_class c
  JOIN ns ON ns.oid=c.relnamespace WHERE relkind IN ('r','S','v','m','p','f')
), objects(kind, label, owner, acl, attrs) AS (
  SELECT 'schema', nspname::text, nspowner, coalesce(nspacl,acldefault('n',nspowner)), NULL::jsonb FROM ns
  UNION ALL
  SELECT 'relation', label, relowner, coalesce(relacl,acldefault(
    CASE WHEN relkind='S' THEN 'S'::"char" ELSE 'r'::"char" END,relowner)),
    jsonb_build_array(relkind,relrowsecurity,relforcerowsecurity,relpersistence)
  FROM rel
  UNION ALL
  SELECT 'column', label||'.'||quote_ident(a.attname), relowner, attacl,
    jsonb_build_array(format_type(atttypid,atttypmod),attnotnull,attidentity,attgenerated,
                      pg_get_expr(adbin,adrelid))
  FROM rel JOIN pg_attribute a ON attrelid=rel.oid
  LEFT JOIN pg_attrdef ON adrelid=rel.oid AND adnum=attnum
  WHERE attnum>0 AND NOT attisdropped
  UNION ALL
  SELECT 'routine', p.oid::regprocedure::text, proowner, coalesce(proacl,acldefault('f',proowner)),
    to_jsonb(pg_get_functiondef(p.oid))
  FROM pg_proc p JOIN ns ON ns.oid=pronamespace
  UNION ALL
  SELECT 'default', nspname||':'||defaclobjtype::text, defaclrole, defaclacl, NULL
  FROM pg_default_acl JOIN ns ON ns.oid=defaclnamespace
  UNION ALL
  SELECT 'policy', label, relowner, NULL, jsonb_build_array(polname,polcmd,polpermissive,
    ARRAY(SELECT CASE WHEN x=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x) END AS role_name FROM unnest(polroles) x ORDER BY role_name),
    pg_get_expr(polqual,polrelid),pg_get_expr(polwithcheck,polrelid))
  FROM pg_policy JOIN rel ON rel.oid=polrelid
  UNION ALL
  SELECT 'sequence', label, rel.relowner, NULL, jsonb_build_array(to_jsonb(s)-'seqrelid',
    t.oid::regclass::text,a.attname,d.deptype)
  FROM pg_sequence s JOIN rel ON rel.oid=seqrelid
  LEFT JOIN pg_depend d ON d.classid='pg_class'::regclass AND d.objid=seqrelid
    AND d.refclassid='pg_class'::regclass AND d.deptype IN ('a','i')
  LEFT JOIN pg_class t ON t.oid=d.refobjid
  LEFT JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=d.refobjsubid
), records AS (
  SELECT jsonb_build_array(kind,label,pg_get_userbyid(owner),attrs,
    (SELECT jsonb_agg(entry ORDER BY entry::text COLLATE "C") FROM (
      SELECT jsonb_build_array(pg_get_userbyid(grantor),
        CASE WHEN grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(grantee) END,
        privilege_type,is_grantable) AS entry FROM aclexplode(acl)
    ) grants))::text AS line FROM objects
)
SELECT encode(sha256(convert_to(string_agg(line,E'\n' ORDER BY line COLLATE "C"),'UTF8')),'hex')
FROM records;
SELECT format('SELECT last_value,is_called FROM %I.%I', nspname, relname)
FROM pg_class JOIN pg_namespace ON pg_namespace.oid=relnamespace
WHERE relkind='S' AND nspname = ANY(string_to_array(:'scope', ','))
ORDER BY nspname COLLATE "C", relname COLLATE "C"
\gexec
ROLLBACK;
