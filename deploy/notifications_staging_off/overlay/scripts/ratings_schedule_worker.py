"""Standalone scheduled Yandex ratings and aggregate cards. OFF by default."""
import asyncio
import logging
import os


async def main():
    if (os.getenv("WOKKER_RATINGS_SCHEDULE_WORKER_MODE") != "external" or
            os.getenv("WOKKER_YANDEX_RATINGS_WORKER") != "1"):
        return 0
    try:
        from scripts.vendor_worker import primary_witness_guard
        from routes import yandex_ratings as ratings
        from utils import ratings_schedule_runtime as runtime, yandex_db
        if not yandex_db.enabled() or not ratings.worker_enabled():
            raise runtime.Denied("ratings_worker_configuration")
        primary_witness_guard()
        with runtime.admission("external", ratings.get_conn, ratings.owner()):
            pass
        await ratings.worker(execution="external")
        return 0
    except Exception:
        logging.getLogger(__name__).error("Ratings standalone worker refused")
        return 78
    finally:
        from db import close_pool
        close_pool()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
