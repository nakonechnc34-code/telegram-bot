"""Entrypoints for the private rehearsal only. No app.py or live provider."""
import asyncio
import os
from pathlib import Path
import signal
import sys
import threading

import psycopg2

DB = "wokker_iiko_kernel_fixture"
SOCKET = "/var/run/postgresql"
ROLES = {"admin": "fixture_admin", "iiko": "wokker_iiko_kernel_writer",
         "sales": "wokker_iiko_kernel_sales", "portal": "portal_fixture"}


def secret(name):
    return Path("/keys", name).read_text().strip()


def connect(name):
    return psycopg2.connect(host=SOCKET, dbname=DB, user=ROLES[name], password=secret(name),
                            connect_timeout=3, options="-c statement_timeout=15000")


def prepare(cur):
    import seed
    from psycopg2 import sql
    from utils.security import hash_password
    import fixture_common as fixture
    from utils.modular_iiko_collector import mapping_digest
    from utils.iiko_sales import RestaurantCard

    seed.create_schema(cur)
    # #928 supplies 17 synthetic points, #924 supplies f01 via the actual collector.
    if seed.publish(cur, first_point=2)["state"] != "fresh":
        raise RuntimeError("seed refused")
    cur.execute(Path("gate.sql").read_text())
    cur.execute(Path("collector.sql").read_text())
    cur.execute("""UPDATE wokker_iiko_kernel_lab.plan SET restaurant='f01',mapping=%s
                   WHERE restaurant=%s AND account=%s""",
                (mapping_digest(RestaurantCard("f01", "Fixture Point", "A1")),
                 fixture.RESTAURANT, str(fixture.ACCOUNT)))
    if cur.rowcount != 1:
        raise RuntimeError("incorrect source")
    for role in ("iiko", "sales", "portal"):
        cur.execute(sql.SQL("ALTER ROLE {} PASSWORD %s").format(sql.Identifier(ROLES[role])), (secret(role),))
    cur.execute("""
        GRANT CONNECT ON DATABASE wokker_iiko_kernel_fixture TO portal_fixture;
        ALTER TABLE users ADD COLUMN password_hash text, ADD COLUMN login_lock boolean;
        GRANT UPDATE(login_lock) ON users TO portal_fixture;
        UPDATE users SET login='lab01', password_hash=%s WHERE user_id=1
    """, (hash_password(secret("login")),))


def init(action):
    import seed
    conn = connect("admin")
    conn.autocommit = True
    with conn.cursor() as cur:
        if action == "schema":
            os.environ.update(DATABASE_URL="unused", ADMIN_PASSWORD="unused")
            prepare(cur)
        elif action == "reports":
            with conn:
                seed.load_reports(cur)
                cur.execute("""SELECT count(*),sum(total_amount) FROM sales_records
                               WHERE sale_date=current_date AND restaurant_key='f01'""")
                count, value = cur.fetchone()
                if count != 2 or str(value) != "123.40":
                    raise RuntimeError("collector data mismatch")
                cur.execute("SELECT count(*) FROM fixture_pin")
                if cur.fetchone()[0] != 18:
                    raise RuntimeError("incomplete scope")
        else:
            raise ValueError()
    conn.close()


def kernel():
    import collector_fixture as lab
    # Change only the test socket transport and the fixture directory key.
    lab.writer = lambda: connect("iiko")
    lab.RESTAURANT = "f01"
    lab.MAPPING = lab.mapping_digest(lab.iiko_sales.RestaurantCard("f01", "Fixture Point", "A1"))
    conn = connect("iiko")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("SELECT pg_try_advisory_lock(928924)")
    if not cur.fetchone()[0]:
        raise RuntimeError("another collector")
    cur.execute("SELECT state FROM wokker_iiko_kernel_lab.plan WHERE restaurant='f01'")
    state = cur.fetchone()[0]
    if state == "pending":
        collector = lab.Collector()
        try:
            if collector.execute("ok") != "published" or collector.provider.bad or not collector.provider.calls:
                raise RuntimeError("collector refused")
            print("synthetic #920 published", len(collector.provider.calls), "loopback requests")
        finally:
            collector.provider.close()
    elif state != "published":
        raise RuntimeError("uncertain owner, no replay")
    # Frozen registration. Reboot never refreshes or republishes this fixture.
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    Path("/tmp/ready").touch()
    # The durable claim survives database maintenance. Once published this
    # process has no scheduled writes. DB health is checked on a fresh socket.
    stop.wait()
    conn.close()


def main():
    name = sys.argv[1]
    if (os.getenv("WOKKER_VPS_SYNTHETIC") != "1" or os.getenv("SALES_LAB") != "1"
            or os.getuid() != {"iiko": 10001, "sales": 10002, "portal": 10003, "init": 10004}[name]
            or any(os.getenv(k) for k in ("DATABASE_URL", "IIKO_CLOUD_APP_ID", "IIKO_CLOUD_CLIENT_SECRET",
                                          "IIKO_CLOUD_API_KEY", "WOKKER_PORTAL_SESSION_SECRET"))):
        raise SystemExit("fixture refused")
    if name == "init":
        init(sys.argv[2])
    elif name == "iiko":
        kernel()
    elif name == "sales":
        import reader
        asyncio.run(reader.main(password=secret("sales")))
    else:
        import portal
        portal.serve()


if __name__ == "__main__":
    main()
