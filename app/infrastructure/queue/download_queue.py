"""Очередь загрузок: воркеры, bounded queue, graceful shutdown."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, TypeVar

from app.infrastructure.queue.exceptions import UserPendingLimitExceeded

logger = logging.getLogger(__name__)
T = TypeVar("T")

_QueueItem = tuple[
    Callable[[], Any] | None,
    asyncio.Future[Any] | None,
    str,
    float,
    int | None,
]


class DownloadQueue:
    def __init__(
        self,
        worker_count: int = 2,
        max_queue_size: int = 100,
        *,
        max_pending_per_user: int | None = None,
    ) -> None:
        self._worker_count = max(1, worker_count)
        self._max_queue_size = max(1, max_queue_size)
        self._max_pending_per_user = max_pending_per_user
        self._queue: asyncio.Queue[_QueueItem] = asyncio.Queue(maxsize=self._max_queue_size)
        self._workers: list[asyncio.Task[None]] = []
        self._running = False
        self._stopping = False
        self._submitted = 0
        self._completed = 0
        self._user_active: dict[int, int] = {}

    @property
    def is_accepting_jobs(self) -> bool:
        """False во время остановки или до start()."""
        return self._running and not self._stopping

    async def start(self) -> None:
        if self._running:
            return
        self._stopping = False
        for i in range(self._worker_count):
            self._workers.append(
                asyncio.create_task(self._worker_loop(i), name=f"download-worker-{i}")
            )
        self._running = True
        logger.info("Очередь загрузок: %s воркер(ов)", self._worker_count)

    async def stop(self, *, drain_timeout_sec: float = 10.0) -> None:
        if not self._running:
            return
        self._stopping = True
        try:
            await asyncio.wait_for(self._queue.join(), timeout=drain_timeout_sec)
        except asyncio.TimeoutError:
            logger.warning("Очередь загрузок: drain timeout after %.1fs", drain_timeout_sec)
        for _ in self._workers:
            await self._queue.put((None, None, "shutdown", time.monotonic(), None))
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        self._running = False
        self._user_active.clear()
        logger.info("Очередь загрузок остановлена")

    async def _worker_loop(self, idx: int) -> None:
        logger.debug("worker %s запущен", idx)
        while True:
            fn, fut, job_id, enqueued_at, _uid = await self._queue.get()
            try:
                if fn is None:
                    return
                loop = asyncio.get_running_loop()
                started = time.monotonic()
                result = await loop.run_in_executor(None, fn)
                duration_ms = (time.monotonic() - started) * 1000.0
                wait_ms = (started - enqueued_at) * 1000.0
                if fut is not None and not fut.done():
                    fut.set_result(result)
                logger.debug(
                    "queue worker=%s job=%s wait_ms=%.1f exec_ms=%.1f qsize=%s",
                    idx,
                    job_id,
                    wait_ms,
                    duration_ms,
                    self._queue.qsize(),
                )
            except Exception as e:
                if fut is not None and not fut.done():
                    fut.set_exception(e)
            finally:
                self._completed += 1
                self._queue.task_done()

    def _decr_user(self, user_id: int) -> None:
        n = self._user_active.get(user_id, 0) - 1
        if n <= 0:
            self._user_active.pop(user_id, None)
        else:
            self._user_active[user_id] = n

    async def submit(
        self,
        fn: Callable[[], T],
        *,
        job_id: str = "job",
        user_id: int | None = None,
    ) -> T:
        if not self._running or self._stopping:
            raise RuntimeError("download queue is stopped")
        if self._queue.full():
            raise OverflowError("download queue is full")
        if user_id is not None and self._max_pending_per_user is not None:
            n = self._user_active.get(user_id, 0)
            if n >= self._max_pending_per_user:
                raise UserPendingLimitExceeded()
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[T] = loop.create_future()
        self._submitted += 1
        if user_id is not None:
            self._user_active[user_id] = self._user_active.get(user_id, 0) + 1
        try:
            await self._queue.put((fn, fut, job_id, time.monotonic(), user_id))
        except Exception:
            if user_id is not None:
                self._decr_user(user_id)
            raise
        try:
            return await fut
        finally:
            if user_id is not None:
                self._decr_user(user_id)

    def snapshot(self) -> dict[str, int]:
        return {
            "qsize": self._queue.qsize(),
            "submitted": self._submitted,
            "completed": self._completed,
            "workers": len(self._workers),
        }
