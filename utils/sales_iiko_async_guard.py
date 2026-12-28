"""OFF-only asyncpg bridge to the existing serial Sales admission SQL.

No environment switch, production pool, HTTP client or entry point is wired.
Trusted callers must supply the independently attested account scope and a
transport which proves the entire response was consumed. No automatic retry.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from threading import Event, Thread
from time import monotonic
from uuid import UUID

from utils import sales_iiko_read_guard as guard
from utils.sales_iiko_supervised_read import ReadOutcome


@dataclass(frozen=True)
class PacedResponse:
    """Trusted complete response only; not a marker for local exceptions."""
    value: object
    outcome: str = "success"
    retry_after: object = None


class _Cursor:
    """Private bridge: run the exact existing guard, not a second SQL policy.

    Only used by the guard functions in one thread, one asyncpg connection.
    No untrusted SQL, no interpolation, no provider work on this connection.
    """
    def __init__(self, conn, loop):
        self.conn = conn
        self.loop = loop
        self.rows = iter(())

    async def _query(self, query, values):
        stmt = await self.conn.prepare(query, timeout=1)
        parameters = stmt.get_parameters()
        if len(parameters) != len(values):
            raise ValueError("guard parameter mismatch")
        params = [UUID(v) if p.name == "uuid" and type(v) is str else v
                  for p, v in zip(parameters, values)]
        rows = await stmt.fetch(*params, timeout=1)
        attributes = stmt.get_attributes()
        # asyncpg represents PostgreSQL +/-infinity timestamptz as naive
        # datetime extrema; psycopg2's guard sees aware timestamptz. Only
        # normalize these exact sentinels, never ordinary naive timestamps.
        def normalize(value, attribute):
            if (attribute.type.name == "timestamptz" and type(value) is datetime
                    and value.tzinfo is None and value in (datetime.min,datetime.max)):
                return value.replace(tzinfo=timezone.utc)
            return value
        return [tuple(normalize(v,a) for v,a in zip(row,attributes)) for row in rows]

    def execute(self, query, values=()):
        pieces = query.split("%s")
        if len(pieces) != len(values) + 1:
            raise ValueError("guard placeholder mismatch")
        query = pieces[0] + "".join("$" + str(i) + part
                                    for i, part in enumerate(pieces[1:], 1))
        future = asyncio.run_coroutine_threadsafe(self._query(query, values), self.loop)
        try:
            self.rows = iter(future.result(timeout=3))
        except BaseException:
            future.cancel()
            raise

    def fetchone(self):
        return next(self.rows, None)


class SerialAsyncGuard:
    """One exact scope, owner and existing immutable fast_all policy.

    The caller owns an asyncpg pool configured for the correct database and
    attested role. No fallback pool, credentials, or auto-provisioning here.
    Only a trusted, explicitly enabled caller can submit a transport attempt.
    """
    def __init__(self, pool, *, scope, account_scope, owner_instance,
                 policy=guard.FAST_ALL_PACE_POLICY, enabled=False):
        self._pool = pool
        self._scope = scope
        self._owner = owner_instance
        self._enabled = enabled is True
        self._bound = (type(scope) is UUID and type(account_scope) is UUID
                       and scope == account_scope and type(owner_instance) is UUID
                       and type(policy) is str and policy == guard.FAST_ALL_PACE_POLICY)
        self._tasks = set()

    async def _transaction(self, operation, *args, **kwargs):
        # Acquisition, SQL and release bounded; short transaction only. If the
        # ack is lost the caller may not infer rollback. No transport inside.
        async with asyncio.timeout(15), self._pool.acquire(timeout=2) as conn:
            async with conn.transaction():
                await conn.execute("SET LOCAL statement_timeout='1000ms'", timeout=1)
                await conn.execute("SET LOCAL lock_timeout='100ms'", timeout=1)
                await conn.execute("SET LOCAL idle_in_transaction_session_timeout='3000ms'", timeout=1)
                cur = _Cursor(conn, asyncio.get_running_loop())
                task = asyncio.create_task(asyncio.to_thread(operation,cur,*args,**kwargs))
                # Never release the connection while bridge SQL is in flight.
                try:
                    value = await asyncio.shield(task)
                except asyncio.CancelledError:
                    await asyncio.shield(task)
                    raise
            return value  # transaction context acknowledged COMMIT

    async def _unknown(self, token):
        try:
            await self._transaction(guard.mark_uncertain,self._scope,token,self._owner)
        except Exception:
            pass  # committed serial permit still excludes other operations
        return ReadOutcome("uncertain")

    async def _run(self, token, kind, read, timeout, stop, preview=None):
        deadline = monotonic() + timeout
        if stop.is_set():
            return ReadOutcome("cancelled")
        try:
            status, _ = await self._transaction(
                guard.claim,self._scope,token,self._owner,kind,enabled=True,
                pace_policy=guard.FAST_ALL_PACE_POLICY)
        except Exception:
            return await self._unknown(token)
        if status != "granted":
            return ReadOutcome(status)
        if stop.is_set() or monotonic() >= deadline:
            # Cancellation/elapsed budget after commit remains unknown even
            # if this wrapper can prove no thread started. Do not silently
            # release the operator's exact permit on an interrupted request.
            return await self._unknown(token)

        result = []
        def invoke():
            try:
                if preview is None:
                    result.append(read())
                else:
                    from utils import iiko_serial_transport_gate as serial
                    from utils.sales_iiko_preview_witness import matched_closed_day_response
                    from utils.sales_iiko_supervised_read import CompleteResponse
                    with serial._preview_scope(self._scope,self._owner,token,deadline,stop) as steps:
                        name,code,day,opener = preview
                        witness = matched_closed_day_response(name,code,day,opener=opener,enabled=True)
                        if type(witness) is CompleteResponse and serial.preview_complete(steps):
                            result.append(PacedResponse(witness.value))
            except BaseException:
                pass  # neither exception nor partial data is completion proof
        worker = Thread(target=invoke, daemon=True)
        try:
            worker.start()
            while worker.is_alive():
                remaining = deadline - monotonic()
                if stop.is_set() or remaining <= 0:
                    return await self._unknown(token)
                await asyncio.sleep(min(remaining, 0.02))
            worker.join()  # actual thread termination, not Task/Future cancel
            if (stop.is_set() or monotonic() >= deadline or len(result) != 1
                    or type(result[0]) is not PacedResponse
                    or not guard._valid_outcome(result[0].outcome,result[0].retry_after)):
                return await self._unknown(token)
            response = result[0]
            try:
                proven = await self._transaction(
                    guard.finish_proven,self._scope,token,self._owner,proof="joined",
                    pace_policy=guard.FAST_ALL_PACE_POLICY,
                    paced_outcome=response.outcome,retry_after=response.retry_after)
            except Exception:
                return await self._unknown(token)
            if proven is not True:
                return await self._unknown(token)
            # If caller cancelled during commit, do not report the result or
            # retry. The exact already-proven terminal row may have committed.
            if stop.is_set() or monotonic() >= deadline:
                return await self._unknown(token)
            return ReadOutcome("complete",response.value)
        except BaseException:
            await self._unknown(token)
            raise

    async def execute_preview(self, *, token, name, code, day, opener, timeout):
        """Exact existing read-only closed-day parser, never generic capability.

        Still unwired: the caller must independently verify provider scope,
        closed date/point authorization and pass a trusted opener. No default
        opener, no permission to contact the real provider from this draft.
        """
        from datetime import date
        from utils import iiko_serial_transport_gate as serial
        if not self._enabled or not serial.enabled():
            return ReadOutcome("disabled")
        if (not serial.account_matches(self._scope) or type(name) is not str
                or type(code) is not str or not name.strip() or not code.strip()
                or type(day) is not date or opener is None):
            return ReadOutcome("unavailable")
        return await self._execute(token=token,kind="preview",read=None,timeout=timeout,
                                   preview=(name,code,day,opener))

    async def execute(self, *, token, kind, read, timeout):
        from utils import iiko_serial_transport_gate as serial
        if not serial._off():
            # Generic callbacks cannot issue a production transport capability.
            return ReadOutcome("unavailable")
        return await self._execute(token=token,kind=kind,read=read,timeout=timeout)

    async def _execute(self, *, token, kind, read, timeout, preview=None):
        if not self._enabled:
            return ReadOutcome("disabled")
        if (not self._bound or type(token) is not UUID
                or kind not in ("background","preview") or (preview is None and not callable(read))
                or type(timeout) not in (int,float) or not isfinite(timeout)
                or not 0 < timeout <= 58):
            return ReadOutcome("unavailable")
        stop = Event()
        task = asyncio.create_task(self._run(token,kind,read,timeout,stop,preview))
        self._tasks.add(task)
        def done(finished):
            self._tasks.discard(finished)
            if not finished.cancelled():
                finished.exception()  # consume background exception
        task.add_done_callback(done)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            stop.set()
            # This orchestration is retained independently of the caller. It
            # must mark unknown even if the caller is cancelled again.
            raise
