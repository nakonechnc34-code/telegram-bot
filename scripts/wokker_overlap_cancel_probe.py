"""Offline probe of candidate staff batching cancellation; no DB or provider.

Run with python -m scripts.wokker_overlap_cancel_probe from repository root.
This demonstrates an evidence gap, not an activation or delivery test.
"""
import asyncio
import threading

from utils.wokker_notification_batch import drain_staff


async def probe():
    started = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    entered = []
    accepted = []

    def fake_send():
        with lock:
            entered.append(1)
            if len(entered) == 4:
                started.set()
        if not release.wait(5):
            raise AssertionError("offline fake was not released")
        with lock:
            accepted.append(1)
        return "accepted"

    async def deliver():
        return await asyncio.to_thread(fake_send)

    task = asyncio.create_task(drain_staff(deliver, lambda: True))
    try:
        assert await asyncio.to_thread(started.wait, 2), "four fake sends did not start"
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("batch did not cancel")
        with lock:
            assert len(entered) == 4 and len(accepted) == 0
        # The await is cancelled but actual blocking functions are not joined.
        # This is deliberately not a receipt/claim protocol test.
        print("PASS: cancelled batch still has four active offline sends")
    finally:
        release.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    for _ in range(100):
        with lock:
            if len(accepted) == 4:
                break
        await asyncio.sleep(.01)
    with lock:
        assert len(accepted) == 4
    print("PASS: all four offline fake sends can accept after cancellation")


if __name__ == "__main__":
    asyncio.run(probe())
