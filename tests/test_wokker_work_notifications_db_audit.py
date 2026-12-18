import asyncio
import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from utils.wokker_notification_db_audit import audit_notification_role


def test_audit_has_no_fallback_and_exposes_only_fixed_fields():
    conn = AsyncMock()
    conn.fetchrow.return_value = None
    result = asyncio.run(audit_notification_role(
        conn, expected_role="fixture_worker", expected_database="fixture_db"))
    assert len(result) == 6 and not any(result.values())
    args = conn.fetchrow.await_args
    assert args.args[1:] == ("fixture_worker", "fixture_db", "public")
    assert args.kwargs == {"timeout": 3}
    with pytest.raises(ValueError):
        asyncio.run(audit_notification_role(conn, expected_role="", expected_database="fixture_db"))
    conn.fetchrow.assert_awaited_once()


def test_db_audit_rejects_grants_on_sensitive_operational_tables():
    dsn = "postgresql://ci:ci@127.0.0.1:5432/wokker_work_ci"
    if os.getenv("WOKKER_WORK_CI_DSN") != dsn:
        pytest.skip("requires dedicated disposable PostgreSQL")
    import asyncpg

    async def verify():
        tag = uuid4().hex
        schema, user, password = "audit_" + tag, "worker_" + tag, uuid4().hex
        admin = await asyncpg.connect(dsn)
        worker = None
        try:
            # All interpolated identifiers/passwords are fixed prefixes and locally generated hex.
            await admin.execute(f"CREATE ROLE {user} LOGIN PASSWORD '{password}'")
            await admin.execute(f"CREATE SCHEMA {schema}; GRANT USAGE ON SCHEMA {schema} TO {user}")
            for name in ("users", "web_sessions", "wokker_native_push_devices",
                         "wokker_notification_outbox", "wokker_notification_deliveries",
                         "wokker_notification_supervisor", "wokker_notification_recipient_claims",
                         "wokker_notification_supervisor_progress"):
                await admin.execute(f"CREATE TABLE {schema}.{name}(id bigint PRIMARY KEY)")
            worker = await asyncpg.connect(host="127.0.0.1", port=5432,
                                           database="wokker_work_ci", user=user, password=password)
            options = dict(expected_role=user, expected_database="wokker_work_ci", schema=schema)
            assert all((await audit_notification_role(worker, **options)).values())
            await admin.execute(f"GRANT SELECT(id), UPDATE(id) ON {schema}.users TO {user}")
            exposed = await audit_notification_role(worker, **options)
            assert not exposed["no_direct_account_reads"] and not exposed["no_business_writes"]
            await admin.execute(f"GRANT UPDATE(id) ON {schema}.wokker_notification_deliveries TO {user}")
            assert not (await audit_notification_role(worker, **options))["no_direct_queue_writes"]
            unsafe_admin = await audit_notification_role(admin, **options)
            assert not unsafe_admin["expected_identity"] and not unsafe_admin["restricted_role"]
        finally:
            if worker is not None:
                await worker.close()
            try:
                await admin.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
                await admin.execute(f"DROP ROLE IF EXISTS {user}")
            finally:
                await admin.close()

    asyncio.run(verify())
