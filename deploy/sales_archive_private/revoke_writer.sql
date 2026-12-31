-- Run only after separately approved successful one-time insert in the exact new projection.
BEGIN;
DO $$ BEGIN
 IF current_database() NOT IN ('sales_archive_groups_fixture','sales_archive_groups_private')
    OR current_setting('server_version_num') <> '170012'
    OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses') <> ''
    OR (SELECT count(*) FROM archive_private.binding)<>1
    OR (SELECT count(*) FROM archive_private.groups)<>(SELECT group_count FROM archive_private.binding)
 THEN RAISE EXCEPTION 'archive writer revoke HOLD'; END IF;
END $$;
REVOKE INSERT(singleton,binding_sha,source_sha,approval_sha,source_class,restaurant,day,amount,group_sha,revision,group_count,expires_at)
 ON archive_private.binding FROM wokker_archive_group_writer;
REVOKE INSERT(singleton,hour,payment,retained_rows,amount) ON archive_private.groups FROM wokker_archive_group_writer;
ALTER ROLE wokker_archive_group_writer NOLOGIN;
DO $$ BEGIN
 EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM wokker_archive_group_writer',current_database());
END $$;
COMMIT;
