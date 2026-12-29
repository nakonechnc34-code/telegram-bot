-- Canonical synthetic metadata: no data rows or role password hashes.
WITH ns AS (SELECT * FROM pg_namespace WHERE nspname IN ('public','wokker_push_policy','wokker_push_runtime',
'wokker_stoplists_plan','wokker_vendor_reviews','wokker_yandex_acl','wokker_yandex_collector','wokker_yandex_health','wokker_yandex_ratings')),
objects AS (
 SELECT jsonb_build_array('namespace',nspname,pg_get_userbyid(nspowner))::text AS item FROM ns
 UNION ALL SELECT jsonb_build_array('relation',n.nspname,c.relname,c.relkind,pg_get_userbyid(c.relowner),
           c.relrowsecurity,c.relforcerowsecurity)::text FROM ns n JOIN pg_class c ON c.relnamespace=n.oid
       WHERE c.relkind IN ('r','p','S','v','m','f')
 UNION ALL SELECT jsonb_build_array('column',n.nspname,c.relname,a.attnum,a.attname,format_type(a.atttypid,a.atttypmod),
    a.attnotnull,coalesce(pg_get_expr(d.adbin,d.adrelid),''),a.attidentity,a.attgenerated)::text
    FROM ns n JOIN pg_class c ON c.relnamespace=n.oid JOIN pg_attribute a ON a.attrelid=c.oid
    LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
    WHERE c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped
 UNION ALL SELECT jsonb_build_array('constraint',n.nspname,c.conname,pg_get_constraintdef(c.oid),c.convalidated)::text
    FROM ns n JOIN pg_constraint c ON c.connamespace=n.oid
 UNION ALL SELECT jsonb_build_array('index',n.nspname,t.relname,idx.relname,pg_get_indexdef(i.indexrelid),i.indisvalid,i.indisready)::text
    FROM ns n JOIN pg_class t ON t.relnamespace=n.oid JOIN pg_index i ON i.indrelid=t.oid JOIN pg_class idx ON idx.oid=i.indexrelid
 UNION ALL SELECT jsonb_build_array('policy',n.nspname,c.relname,p.polname,p.polcmd,p.polpermissive,
      ARRAY(SELECT coalesce(r.rolname,'PUBLIC') FROM unnest(p.polroles) o(oid) LEFT JOIN pg_roles r ON r.oid=o.oid ORDER BY 1),
      pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid))::text
    FROM ns n JOIN pg_class c ON c.relnamespace=n.oid JOIN pg_policy p ON p.polrelid=c.oid
 UNION ALL SELECT jsonb_build_array('function',n.nspname,p.proname,pg_get_function_identity_arguments(p.oid),
         pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,md5(pg_get_functiondef(p.oid)))::text
    FROM ns n JOIN pg_proc p ON p.pronamespace=n.oid WHERE p.prokind='f'
 UNION ALL SELECT jsonb_build_array('sequence',n.nspname,c.relname,s.seqstart,s.seqincrement,s.seqmax,s.seqmin,s.seqcache,s.seqcycle)::text
    FROM ns n JOIN pg_class c ON c.relnamespace=n.oid JOIN pg_sequence s ON s.seqrelid=c.oid
)
SELECT item FROM objects ORDER BY item;
