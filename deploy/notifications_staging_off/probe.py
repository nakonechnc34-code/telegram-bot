"""Synthetic no-network import check; only run in the disposable exact CI tree."""
import asyncio
import importlib
import os
import pathlib
import socket
import subprocess
import sys
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

def refuse(*a, **k):
    raise AssertionError("database/network/process forbidden")

def main():
    for k in tuple(os.environ):
        if k.startswith("WOKKER_") or k in ("DATABASE_URL","ADMIN_PASSWORD","VAPID_PRIVATE_KEY","VAPID_PUBLIC_KEY","SENTRY_DSN"):
            os.environ.pop(k,None)
    os.environ.update(DATABASE_URL="postgresql://fixture@127.0.0.1/fixture",ADMIN_PASSWORD="synthetic-only",
                      PYTHON_DOTENV_DISABLED="1",WOKKER_VENDOR_WORKER_MODE="off")
    import psycopg2
    from psycopg2 import pool
    import asyncpg
    with patch.object(socket.socket,"connect",refuse),patch.object(socket.socket,"connect_ex",refuse),patch.object(socket.socket,"sendto",refuse),patch.object(socket,"create_connection",refuse),patch.object(socket,"getaddrinfo",refuse),patch.object(psycopg2,"connect",refuse),patch.object(pool,"ThreadedConnectionPool",refuse),patch.object(asyncpg,"create_pool",refuse),patch.object(subprocess,"Popen",refuse):
        for module in (
            "scripts.vendor_worker","scripts.review_alert_worker","scripts.ratings_schedule_worker","scripts.stoplists_worker",
            "utils.vendor_worker_runtime","utils.vendor_periodic_intake","utils.vendor_periodic_receiver","utils.vendor_reverse_snapshot_worker",
            "utils.vendor_observation_transport","utils.vendor_review_worker","utils.review_alert_runtime","utils.ratings_schedule_runtime",
            "utils.yandex_db","routes.vendor_reviews","routes.yandex_collector","routes.yandex_ratings","utils.yandex_rating_image"):
            importlib.import_module(module)
        for mod in ("vendor_worker","review_alert_worker","ratings_schedule_worker"):
            assert asyncio.run(importlib.import_module("scripts."+mod).main())==0
        stop=importlib.import_module("scripts.stoplists_worker")
        assert stop.main()==0
        os.environ["WOKKER_STOPLIST_WORKER_MODE"]="external"
        assert stop.main()==78
        import db
        assert db._pool is None and db._async_pool is None
        assert "app" not in sys.modules
    print("NOTIFICATIONS_FULL_MIXED_IMPORTS_OFF_NO_DB_NO_NETWORK_OK")

if __name__=="__main__":
    main()
