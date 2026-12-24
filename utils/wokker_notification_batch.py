"""Bound staff fan-out without staging a second in-memory queue."""
import asyncio


async def drain_staff(deliver, enabled, *, seconds=6, rounds=32):
    """Each call claims at most one row. Give in-flight receipts time to finish."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    for _ in range(rounds):
        if not enabled() or loop.time() >= deadline:
            return
        # The DB serializes each unique claim, including across replicas.
        # Never leave sibling attempts running after an ordinary provider error.
        results = await asyncio.gather(*(deliver() for _ in range(4)), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
        if all(result is None for result in results):
            return
