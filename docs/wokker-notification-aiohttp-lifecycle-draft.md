# Lifecycle handoff (not wired)

The current Amvera configuration runs `python app.py`. The app creates an
aiohttp AppRunner and starts existing asynchronous tasks in `main`. Neither
source proves a one-replica production deployment. Startup must depend on the
existing cross-replica durable generation lease, never on a task marker alone.

This cleanup context is not registered. Before doing so adapt the synchronous
psycopg notification code to an asynchronous DB implementation, or an isolated
operator-managed process with a verified hard stop and shutdown lease handling.
Calling psycopg from the aiohttp event loop could block every user request.
`asyncio.to_thread` alone cannot stop a blocking DB/network operation when
cleanup cancels its awaiter. Do not copy the disposable test connection or
simulate cancellation as a successful production shutdown.

The production admission adapter must validate the exact applied schema,
constraints and indexed plans on the approved runtime database, then bind
source flags, expected Firebase project and configured sender, and make no
credentials/provider request while off. No context should be installed until
these steps and timeout/cancellation tests for the actual adapter are reviewed.
The approved operator must separately confirm backup/restore and a real
single consenting handset before any live sender gate is enabled. Medbooks are
not admitted by this worker; no rescheduling or production edits are part of
this draft.
