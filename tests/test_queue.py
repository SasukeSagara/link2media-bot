import pytest

from app.infrastructure.queue.download_queue import DownloadQueue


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
