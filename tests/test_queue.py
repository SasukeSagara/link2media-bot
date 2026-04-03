import asyncio
import threading

import pytest

from app.infrastructure.queue import DownloadQueue
from app.infrastructure.queue.exceptions import UserPendingLimitExceeded


@pytest.mark.asyncio
async def test_queue_snapshot_counts_submitted_and_completed() -> None:
    q = DownloadQueue(worker_count=1, max_queue_size=5)
    await q.start()
    try:
        result = await q.submit(lambda: 42, job_id="t1")
        assert result == 42
        snap = q.snapshot()
        assert snap["submitted"] >= 1
        assert snap["completed"] >= 1
    finally:
        await q.stop()


@pytest.mark.asyncio
async def test_queue_max_pending_per_user_blocks_second_job() -> None:
    q = DownloadQueue(worker_count=1, max_queue_size=5, max_pending_per_user=1)
    await q.start()
    hold = threading.Event()

    def block() -> int:
        hold.wait()
        return 42

    try:
        t1 = asyncio.create_task(q.submit(block, job_id="j1", user_id=99))
        await asyncio.sleep(0.15)
        with pytest.raises(UserPendingLimitExceeded):
            await q.submit(lambda: 1, job_id="j2", user_id=99)
        hold.set()
        assert await t1 == 42
    finally:
        await q.stop()
