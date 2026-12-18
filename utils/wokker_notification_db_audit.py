"""Read-only preflight for a future restricted notification DB role.

This is not a startup admission predicate. It does not prove that the
delivery functions, source checks, indexes or queue constraints are correct.
"""

_SQL = """
WITH rels AS (
    SELECT c.oid, c.relname, c.relowner, c.relkind
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
    WHERE n.nspname=$3 AND c.relkind IN ('r','p','v','m','f')
),
role AS (
    SELECT oid, rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb
        OR rolreplication OR rolbypassrls) AS limited
    FROM pg_catalog.pg_roles WHERE rolname=current_user
)
SELECT
    current_user=$1 AND session_user=$1 AND current_database()=$2 AS expected_identity,
    COALESCE((SELECT limited FROM role), false) AND NOT EXISTS (
        SELECT FROM pg_catalog.pg_roles AS r
        WHERE (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication
            OR r.rolbypassrls OR r.rolname IN ('pg_read_all_data','pg_write_all_data'))
          AND pg_catalog.pg_has_role(r.oid, 'MEMBER')
    ) AS restricted_role,
    (SELECT count(*)=7 FROM rels WHERE relkind IN ('r','p') AND relname IN (
        'users', 'web_sessions', 'wokker_native_push_devices',
        'wokker_notification_outbox', 'wokker_notification_deliveries',
        'wokker_notification_supervisor', 'wokker_notification_recipient_claims'
    )) AND EXISTS (SELECT FROM rels WHERE relname='wokker_notification_supervisor_progress'
                  AND relkind IN ('r','p')) AS required_tables_present,
    EXISTS (SELECT FROM pg_catalog.pg_namespace WHERE nspname=$3
            AND NOT pg_catalog.has_schema_privilege(oid, 'CREATE'))
    AND NOT pg_catalog.has_database_privilege(current_database(), 'CREATE')
    AND NOT EXISTS (
        SELECT FROM rels AS r WHERE r.relname NOT IN (
            'wokker_notification_outbox','wokker_notification_deliveries',
            'wokker_notification_supervisor','wokker_notification_supervisor_progress',
            'wokker_notification_recipient_claims')
        AND (pg_catalog.pg_has_role(r.relowner, 'MEMBER')
          OR pg_catalog.has_table_privilege(r.oid, 'DELETE,TRUNCATE,TRIGGER')
          OR pg_catalog.has_any_column_privilege(r.oid, 'INSERT,UPDATE'))
    ) AS no_business_writes,
    NOT EXISTS (
        SELECT FROM rels AS r
        WHERE r.relname IN ('users','web_sessions','wokker_native_push_devices')
          AND pg_catalog.has_any_column_privilege(r.oid, 'SELECT')
    ) AS no_direct_account_reads,
    NOT EXISTS (
        SELECT FROM rels AS r WHERE r.relname IN (
            'wokker_notification_outbox','wokker_notification_deliveries',
            'wokker_notification_supervisor','wokker_notification_supervisor_progress',
            'wokker_notification_recipient_claims')
        AND (pg_catalog.pg_has_role(r.relowner, 'MEMBER')
          OR pg_catalog.has_table_privilege(r.oid, 'DELETE,TRUNCATE,TRIGGER')
          OR pg_catalog.has_any_column_privilege(r.oid, 'INSERT,UPDATE'))
    ) AS no_direct_queue_writes
"""


async def audit_notification_role(conn, *, expected_role, expected_database, schema="public"):
    """Read catalog/grants only. Return booleans, never row data, names or keys."""
    if any(not isinstance(value, str) or not value or len(value) > 63 or "\x00" in value
           for value in (expected_role, expected_database, schema)):
        raise ValueError("Invalid notification audit configuration")
    row = await conn.fetchrow(_SQL, expected_role, expected_database, schema, timeout=3)
    keys = ("expected_identity", "restricted_role", "required_tables_present",
            "no_business_writes", "no_direct_account_reads", "no_direct_queue_writes")
    return {key: row is not None and row[key] is True for key in keys}
