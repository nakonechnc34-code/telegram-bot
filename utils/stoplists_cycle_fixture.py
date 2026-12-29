"""One bounded synthetic source cycle; OFF, no production sender or verifier.

The live cloud acquisition intentionally provides no FreshnessProof. This
orchestrator proves the handoff contract in a disposable local FixtureStore;
no app registration or provider I/O is supplied here.
"""
import asyncio
from dataclasses import dataclass

from utils.iiko_stoplists_adapter import Snapshot, reconcile_inputs
from utils.iiko_stoplists_cloud import Batch
from utils.stoplists_multi_route_fixture import MultiRouteScheduler, _on, READ_FLAG
from utils.stoplists_outbox_fixture import OutboxError, _utc


@dataclass(frozen=True)
class Result:
    status: str
    confirmed_groups: int = 0
    reservations: int = 0


async def _transaction(fn, *args, **kwargs):
    # psycopg work in a thread is not cancellable. Never release a poll claim
    # while a publication transaction is still running in another thread.
    task = asyncio.create_task(asyncio.to_thread(fn, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await task
        finally:
            raise


async def poll_once(scheduler, routes, points, source_plan, labels, *, read_batch,
                    verify_snapshot, clock):
    """One disposable fixture cycle. All I/O callbacks must be synthetic.

    No retry, provider credential, default reader or synthetic proof generation.
    A separate verifier must provide exact proofs; no proofs => no publication.
    A clock and durable claim guard the full read/verify/publish sequence.
    """
    if type(scheduler) is not MultiRouteScheduler:
        raise OutboxError("fixture_only")
    if not _on(READ_FLAG):
        return Result("disabled")
    claim = await _transaction(scheduler.claim_poll, routes, points, source_plan, _utc(clock()))
    if claim is None:
        return Result("not_due")
    async def work():
        if not _on(READ_FLAG):
            return Result("disabled")
        # Never release the slot early to allow another process to reread while
        # the previous source coroutine is still awaiting its admitted response.
        batch = await read_batch()
        if (type(batch) is not Batch or batch.status != "freshness_unverified"
                or type(batch.snapshot) is not Snapshot or batch.freshness_proven != 0):
            return Result("source_unavailable")
        stamp = _utc(clock())
        if not _on(READ_FLAG):
            return Result("disabled")
        if not claim.started_at <= batch.snapshot.observed_at <= stamp:
            return Result("snapshot_outside_poll")
        # Validate source scope and freshness before invoking the independent
        # verifier, never derive proofs from HTTP 200 / dateAdd / isAlive.
        reconcile_inputs(batch.snapshot, (), current_plan=source_plan, now=stamp)
        proofs = await verify_snapshot(batch.snapshot)
        stamp = _utc(clock())
        if not _on(READ_FLAG):
            return Result("disabled")
        data = reconcile_inputs(batch.snapshot, proofs, current_plan=source_plan, now=stamp)
        count = len(data["proven_live_complete"])
        if not count:
            return Result("freshness_unverified")
        reservations = await _transaction(scheduler.publish, routes, points,
                            source_plan, batch, proofs, labels, stamp, poll_claim=claim)
        return Result("published", count, len(reservations))

    result = Result("blocked")
    try:
        result = await work()
    except asyncio.CancelledError:
        raise
    except Exception:
        result = Result("blocked")
    finally:
        # Expired/replaced claims cannot be freed by an old process. Even a
        # failed read or verifier consumes a complete interval before next poll.
        try:
            finished = await _transaction(scheduler.finish_poll, claim,
                                          source_plan, _utc(clock()))
            if not finished:
                result = Result("claim_unconfirmed")
        except asyncio.CancelledError:
            raise
        except Exception:
            result = Result("claim_unconfirmed")
    return result
