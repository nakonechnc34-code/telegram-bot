"""Standalone Vendor source-to-existing-ledger worker. OFF unless provisioned."""
import asyncio
import os
import logging

from utils import vendor_worker_runtime as runtime


def primary_witness_guard():
    # A standalone worker cannot use the main app's privileged DB account.
    # Require a separately provisioned login with no object ownership / write
    # privileges. The normal dedicated Yandex attestation still runs afterward.
    from db import get_conn
    with get_conn() as db,db.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("""SELECT current_user='wokker_vendor_worker_witness' AND current_user=session_user
          AND NOT r.rolsuper AND NOT r.rolbypassrls AND NOT r.rolcreaterole AND NOT r.rolcreatedb
          AND NOT r.rolreplication AND NOT EXISTS(SELECT FROM pg_auth_members WHERE member=r.oid)
          AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
          AND NOT EXISTS(SELECT FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
            AND (n.nspowner=r.oid OR has_schema_privilege(n.oid,'CREATE')))
          AND NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema' AND c.relkind IN ('r','p','v','m','f')
            AND (c.relowner=r.oid OR has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                 OR has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES')))
          FROM pg_roles r WHERE r.rolname=current_user""")
        if cur.fetchone()!=(True,):raise runtime.Denied('worker_witness_role_required')


async def main():
    if runtime.mode()!='external' or os.getenv('WOKKER_VENDOR_PERIODIC_AUTO_PREPARE')!='1':
        return 0
    try:
        primary_witness_guard()
        from utils import vendor_periodic_intake as auto
        # All existing dedicated role, source, permission, and route guards.
        if auto.config() is None:raise runtime.Denied('worker_configuration_required')
        with runtime.admission('external'):pass
        await auto.run(execution='external')
        return 0
    except Exception:
        logging.getLogger(__name__).error('Vendor standalone worker startup/runtime refused')
        return 1
    finally:
        from db import close_pool
        close_pool()


if __name__=='__main__':
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(asyncio.run(main()))
