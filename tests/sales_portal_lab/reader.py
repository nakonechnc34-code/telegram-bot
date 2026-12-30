"""Standalone synthetic Sales reader. Network disabled, two Unix sockets only."""
import asyncio
from collections import OrderedDict
from datetime import datetime
import json
import os
from pathlib import Path
import re
import signal
import stat

import asyncpg
from utils.sales_overview_bridge import CLOCK, LIMIT, SOCKET, peer_uid


def check(query):
    now = datetime.now(CLOCK)
    keys = query["keys"]
    if (set(query) != {"keys", "id", "view", "refresh", "day", "hour"}
            or not re.fullmatch("[a-f0-9]{32}", query["id"])
            or query["view"] not in ("mobile", "desktop", "pilot")
            or type(query["refresh"]) is not bool or query["refresh"] and query["view"] == "pilot"
            or query["day"] != str(now.date()) or query["hour"] != now.hour
            or type(keys) is not list or not 1 <= len(keys) <= 18
            or any(not re.fullmatch("f(0[1-9]|1[0-8])", k) for k in keys)
            or keys != sorted(set(keys))):
        raise ValueError()
    return now


class Reader:
    def __init__(self, pool):
        self.pool = pool
        self.cache = OrderedDict()
        self.cold = asyncio.Lock()
        self.slots = asyncio.Semaphore(32)

    async def qualified(self, keys, day):
        # The lab has exactly one immutable set of fixture rows, directory,
        # mapping and history. No reuse even after a same-generation refresh.
        count = await self.pool.fetchval("""
            SELECT count(DISTINCT restaurant)
            FROM wokker_iiko_kernel_lab.sales_current
            JOIN public.fixture_pin USING(account,revision,restaurant,mapping,
                                         business_day,generation,digest,observed_at)
            WHERE business_day=$1 AND restaurant=ANY($2::text[]) AND freshness='fresh'
        """, day, keys)
        if count != len(keys):
            raise ValueError("unqualified source")

    async def report(self, q):
        from routes.sales import _dashboard_for_scope
        now = check(q)
        keys, view = q["keys"], q["view"]
        cache_key = (tuple(keys), q["day"], q["hour"], view, q["refresh"])
        await self.qualified(keys, now.date())
        if cache_key not in self.cache:
            async with self.cold:
                if cache_key not in self.cache:
                    live = None if view == "pilot" else "only" if q["refresh"] else "include"
                    response = await _dashboard_for_scope(
                        self.pool, {"period": "1d", "mobile_summary": view == "mobile"},
                        portal=view != "desktop", home_preview=False, now_moscow=now,
                        date_from=now.date(), date_to=now.date(), allowed=keys,
                        scoped_keys=keys, live_turnover=live)
                    if response.status != 200 or len(response.body) > LIMIT - 4096:
                        raise ValueError()
                    self.cache[cache_key] = response.body
                    if len(self.cache) > 32:
                        self.cache.popitem(last=False)
            await self.qualified(keys, now.date())
        check(q)
        self.cache.move_to_end(cache_key)
        return self.cache[cache_key]

    async def serve(self, reader, writer):
        try:
            if self.slots.locked():
                return
            async with asyncio.timeout(4), self.slots:
                if peer_uid(writer) != 10003:
                    return
                query = json.loads(await reader.readline())
                result = await self.report(query)
                # Reuse the renderer’s JSON bytes across users of exactly this scope.
                writer.writelines((b'{"request":', json.dumps(query).encode(), b',"report":', result, b'}\n'))
                await writer.drain()
        except (ValueError, KeyError, TypeError, RecursionError, OSError, asyncpg.PostgresError) as err:
            print("HOLD", type(err).__name__)
        finally:
            writer.close()


async def main(*, password="synthetic_reader_only"):
    if os.getenv("SALES_LAB") != "1":
        return
    path = Path(SOCKET)
    mode = path.parent.lstat()
    if ((os.getuid(), os.getgid(), mode.st_uid, mode.st_gid, stat.S_IMODE(mode.st_mode))
            != (10002, 11002, 10002, 11002, 0o2750) or not stat.S_ISDIR(mode.st_mode)
            or os.getenv("DATABASE_URL") or os.getenv("WOKKER_PORTAL_SESSION_SECRET")):
        raise RuntimeError("fixture refused")
    # Required by shared route imports only. No app.py, workers or default pools.
    os.environ.update(DATABASE_URL="unused", ADMIN_PASSWORD="unused")
    from routes import sales  # noqa: F401

    pool = await asyncpg.create_pool(
        host="/var/run/postgresql", user="wokker_iiko_kernel_sales", password=password,
        database="wokker_iiko_kernel_fixture", min_size=2, max_size=4, command_timeout=3,
        server_settings={"default_transaction_read_only": "on", "search_path": "pg_catalog,public"})
    if not await pool.fetchval("""
        SELECT current_user = 'wokker_iiko_kernel_sales' AND current_setting('transaction_read_only')='on'
        AND NOT has_table_privilege('web_sessions','SELECT,UPDATE')
        AND NOT has_column_privilege('users','permissions','SELECT')
        AND NOT has_table_privilege('sales_records','INSERT,UPDATE,DELETE')
        AND NOT has_table_privilege('wokker_iiko_kernel_lab.account','SELECT,UPDATE')"""):
        raise RuntimeError("fixture ACL")
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    os.umask(0o117)
    async with await asyncio.start_unix_server(Reader(pool).serve, path=SOCKET, limit=2048):
        await stop.wait()
    path.unlink(missing_ok=True)
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
