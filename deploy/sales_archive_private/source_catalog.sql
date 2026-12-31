-- Catalog-only predicate, embedded in a pinned RR READ ONLY source transaction.
-- Exact fields used by #958/#969; no sales/users row is read by this predicate.
WITH expected(rel,col,types) AS (VALUES
 ('restaurants','key',ARRAY['text']),('restaurants','name',ARRAY['text','character varying']),
 ('restaurants','force_status',ARRAY['text','character varying']),
 ('users','user_id',ARRAY['bigint','integer']),('users','position',ARRAY['text','character varying']),
 ('users','is_super_admin',ARRAY['boolean']),('users','is_fired',ARRAY['boolean']),
 ('sales_records','id',ARRAY['integer','bigint']),('sales_records','import_id',ARRAY['integer','bigint']),
 ('sales_records','restaurant_key',ARRAY['text']),('sales_records','sale_date',ARRAY['date']),
 ('sales_records','total_amount',ARRAY['numeric(12,2)']),('sales_records','payment_method',ARRAY['text']),
 ('sales_records','extra_data',ARRAY['jsonb']),
 ('sales_imports','id',ARRAY['integer','bigint']),('sales_imports','restaurant_key',ARRAY['text']),
 ('sales_imports','filename',ARRAY['text']),('sales_imports','file_path',ARRAY['text']),
 ('sales_imports','status',ARRAY['text']),('sales_imports','rows_count',ARRAY['integer','bigint']),
 ('sales_imports','processed_at',ARRAY['timestamp with time zone']),
 ('sales_iiko_snapshots','restaurant_key',ARRAY['text']),('sales_iiko_snapshots','sale_date',ARRAY['date']),
 ('sales_iiko_snapshots','import_id',ARRAY['integer','bigint']),
 ('sales_iiko_snapshots','fingerprint',ARRAY['text']),('sales_iiko_snapshots','observed_at',ARRAY['timestamp with time zone'])
), actual AS (
 SELECT c.relname,a.attname,pg_catalog.format_type(a.atttypid,a.atttypmod) fmt
 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
 WHERE n.nspname='public' AND c.relkind='r' AND a.attnum>0 AND NOT a.attisdropped
), pk(rel,cols) AS (VALUES ('restaurants',ARRAY['key']),('users',ARRAY['user_id']),
 ('sales_records',ARRAY['id']),('sales_imports',ARRAY['id']),('sales_iiko_snapshots',ARRAY['restaurant_key','sale_date'])
), actual_pk AS (
 SELECT t.relname,ARRAY(SELECT a.attname::text
    FROM unnest(c.conkey) WITH ORDINALITY AS k(num,ord)
    JOIN pg_catalog.pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.num ORDER BY k.ord) cols
 FROM pg_catalog.pg_constraint c JOIN pg_catalog.pg_class t ON t.oid=c.conrelid
 JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace
 WHERE n.nspname='public' AND c.contype='p' AND c.convalidated
), fks(rel,col,target,tcol) AS (VALUES
 ('sales_records','import_id','sales_imports','id'),
 ('sales_records','restaurant_key','restaurants','key'),
 ('sales_imports','restaurant_key','restaurants','key'),
 ('sales_iiko_snapshots','import_id','sales_imports','id')
), actual_fk AS (
 SELECT t.relname rel,a.attname col,u.relname target,b.attname tcol
 FROM pg_catalog.pg_constraint c JOIN pg_catalog.pg_class t ON t.oid=c.conrelid
 JOIN pg_catalog.pg_class u ON u.oid=c.confrelid
 JOIN pg_catalog.pg_namespace n ON n.oid=t.relnamespace AND n.nspname='public'
 JOIN pg_catalog.pg_namespace m ON m.oid=u.relnamespace AND m.nspname='public'
 JOIN pg_catalog.pg_attribute a ON a.attrelid=t.oid AND a.attnum=c.conkey[1]
 JOIN pg_catalog.pg_attribute b ON b.attrelid=u.oid AND b.attnum=c.confkey[1]
 WHERE c.contype='f' AND c.convalidated AND cardinality(c.conkey)=1 AND cardinality(c.confkey)=1
)
SELECT (
 NOT EXISTS(SELECT FROM expected e WHERE NOT EXISTS(SELECT FROM actual a
    WHERE a.relname=e.rel AND a.attname=e.col AND
      (a.fmt=ANY(e.types) OR ('character varying'=ANY(e.types) AND a.fmt ~ '^character varying\([0-9]+\)$'))))
 AND NOT EXISTS(SELECT FROM pk e WHERE NOT EXISTS(SELECT FROM actual_pk a WHERE a.relname=e.rel AND a.cols=e.cols))
 AND NOT EXISTS(SELECT FROM fks e WHERE NOT EXISTS(SELECT FROM actual_fk a
    WHERE (a.rel,a.col,a.target,a.tcol)=(e.rel,e.col,e.target,e.tcol)))
) AS schema_ok
