"""Private OFF reader, built separately for each module. No URL/SQL/identity on the wire."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from contract import MODULES, check, need, point
from psycopg2.extras import RealDictCursor


class Worker:
    def __init__(self, module, connect):
        self.module = module
        self.schema = MODULES[module]
        if module == "time":
            from time_read import read
        else:
            from schedule_read import read
        self.read = read
        self.connect = connect
        self.executor = ThreadPoolExecutor(max_workers=2)
        self.capacity = asyncio.Semaphore(2)

    async def __call__(self, scope, op, args):
        need(not self.capacity.locked())
        async with self.capacity:
            return await asyncio.get_running_loop().run_in_executor(self.executor, self.run, scope, op, args)

    def run(self, scope, op, args):
        check(self.module, op, args)
        need(type(scope) is list and 1 <= len(scope) <= 100)
        keys = [point(row[0]) for row in scope]
        need(keys == sorted(set(keys)))
        need(op != "week" or args["restaurant_key"] in keys)
        with closing(self.connect()) as conn, conn:
            conn.set_session(isolation_level="REPEATABLE READ", readonly=True, autocommit=False)
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                # Only module constants occur in identifiers, never request strings.
                cur.execute("SET LOCAL ROLE " + self.schema + "_reader")
                cur.execute("SET LOCAL search_path=pg_catalog," + self.schema)
                cur.execute("SET LOCAL statement_timeout='4s'")
                cur.execute("SET LOCAL lock_timeout='500ms'")
                cur.execute(
                    """SELECT current_user role,current_setting('transaction_read_only') ro,
                    current_setting('server_version_num')::integer/10000 major,
                    set_config('wk.points',%s,true) FROM pg_roles WHERE rolname=current_user AND NOT
                    (rolsuper OR rolcanlogin OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication)""",
                    (json.dumps(keys),),
                )
                status = cur.fetchone()
                need(
                    status
                    and status["role"] == self.schema + "_reader"
                    and status["ro"] == "on"
                    and status["major"] == 17
                )
                cur.execute('SELECT key,name,territory_manager_id FROM restaurants ORDER BY key COLLATE "C"')
                need([[r["key"], r["name"], r["territory_manager_id"]] for r in cur.fetchall()] == scope)
                return self.read(cur, op, args)


if __name__ == "__main__":
    # No real DB/socket configuration or activation path in this source review.
    raise SystemExit(78)
