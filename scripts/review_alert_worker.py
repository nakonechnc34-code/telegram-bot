"""Standalone Vendor/Maps alert worker, OFF unless separately provisioned."""
import asyncio
import logging
import os


async def main():
    if (os.getenv("WOKKER_REVIEW_ALERT_WORKER_MODE") != "external" or
            os.getenv("WOKKER_VENDOR_REVIEW_WORKER") != "1"):
        return 0
    try:
        from scripts.vendor_worker import primary_witness_guard
        from utils import review_alert_runtime as runtime, vendor_review_worker as worker, yandex_db
        from routes import yandex_collector as collector
        if not yandex_db.enabled() or not worker.worker_enabled():
            raise runtime.Denied("alert_worker_configuration")
        primary_witness_guard()
        # Verify exact role, owner, durable epoch and mode before loop.
        with runtime.admission("external", worker.get_conn, collector.owner()):
            pass
        await worker.worker(execution="external")
        return 0
    except Exception:
        logging.getLogger(__name__).error("Review alert standalone worker refused")
        return 78
    finally:
        from db import close_pool
        close_pool()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
