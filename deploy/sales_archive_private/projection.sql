-- REVIEW ONLY: new narrow archive projection, never the existing restored source.
DO $$ BEGIN
 IF current_database() NOT IN ('sales_archive_groups_fixture','sales_archive_groups_private')
    OR current_setting('server_version_num') <> '170012'
    OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses') <> ''
 THEN RAISE EXCEPTION 'archive projection identity HOLD'; END IF;
END $$;
CREATE ROLE wokker_archive_group_owner NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
CREATE ROLE wokker_archive_group_writer LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
CREATE ROLE wokker_archive_group_reader LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
ALTER ROLE wokker_archive_group_reader SET default_transaction_read_only TO on;
DO $$ BEGIN
 EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC',current_database());
 EXECUTE format('GRANT CONNECT ON DATABASE %I TO wokker_archive_group_writer,wokker_archive_group_reader',current_database());
END $$;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA archive_private AUTHORIZATION wokker_archive_group_owner;
SET ROLE wokker_archive_group_owner;
REVOKE ALL ON SCHEMA archive_private FROM PUBLIC;
CREATE TABLE archive_private.binding(
 singleton bool PRIMARY KEY CHECK(singleton), binding_sha text NOT NULL CHECK(binding_sha ~ '^[a-f0-9]{64}$'),
 source_sha text NOT NULL CHECK(source_sha ~ '^[a-f0-9]{64}$'),
 approval_sha text NOT NULL CHECK(approval_sha ~ '^[a-f0-9]{64}$'),
 source_class text NOT NULL CHECK(source_class IN ('RESTORED_FILE_ARCHIVE_V1','SYNTHETIC_ARCHIVE_REHEARSAL_V1')),
 restaurant text COLLATE "C" NOT NULL,day date NOT NULL,
 amount numeric(24,2) NOT NULL CHECK(amount>0),group_sha text NOT NULL CHECK(group_sha ~ '^[a-f0-9]{64}$'),
 revision text NOT NULL CHECK(revision ~ '^[a-f0-9]{64}$'),group_count int NOT NULL CHECK(group_count BETWEEN 1 AND 4096),
 expires_at timestamptz NOT NULL
);
CREATE TABLE archive_private.groups(
 singleton bool NOT NULL CHECK(singleton) REFERENCES archive_private.binding(singleton),
 hour int NOT NULL CHECK(hour BETWEEN 0 AND 23),payment text COLLATE "C" NOT NULL CHECK(char_length(payment) BETWEEN 1 AND 150),
 retained_rows bigint NOT NULL CHECK(retained_rows BETWEEN 1 AND 1000000),amount numeric(24,2) NOT NULL,
 PRIMARY KEY(singleton,hour,payment)
);
CREATE VIEW archive_private.closed_groups WITH(security_barrier=true) AS
 SELECT b.binding_sha,b.source_sha,b.approval_sha,b.source_class,b.restaurant,b.day,b.amount AS total,
        b.group_sha,b.revision,b.group_count,b.expires_at,g.hour,g.payment,g.retained_rows,g.amount
 FROM archive_private.binding b JOIN archive_private.groups g USING(singleton)
 WHERE clock_timestamp()<b.expires_at AND b.day<(clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date
   AND ((current_database()='sales_archive_groups_private' AND b.source_class='RESTORED_FILE_ARCHIVE_V1')
      OR (current_database()='sales_archive_groups_fixture' AND b.source_class='SYNTHETIC_ARCHIVE_REHEARSAL_V1'));
REVOKE ALL ON ALL TABLES IN SCHEMA archive_private FROM PUBLIC;
GRANT USAGE ON SCHEMA archive_private TO wokker_archive_group_writer,wokker_archive_group_reader;
GRANT INSERT(singleton,binding_sha,source_sha,approval_sha,source_class,restaurant,day,amount,group_sha,revision,group_count,expires_at)
 ON archive_private.binding TO wokker_archive_group_writer;
GRANT INSERT(singleton,hour,payment,retained_rows,amount) ON archive_private.groups TO wokker_archive_group_writer;
GRANT SELECT ON archive_private.closed_groups TO wokker_archive_group_reader;
RESET ROLE;
