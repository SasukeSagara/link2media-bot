"""Очередь загрузок: несколько воркеров, FIFO, тяжёлая работа в executor."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class DownloadQueue:
    """
    Очередь задач вида «синхронная функция без аргументов».
    Воркеры последовательно забирают задачи и выполняют их в ThreadPoolExecutor.
    """

    def __init__(self, worker_count: int = 2, max_queue_size: int = 100) -> None:
        self._worker_count = max(1, worker_count)
        self._max_queue_size = max(1, max_queue_size)
        self._queue: asyncio.Queue[
            tuple[Callable[[], Any] | None, asyncio.Future[Any] | None]
        ] = asyncio.Queue(maxsize=self._max_queue_size)
        self._workers: list[asyncio.Task[None]] = []
        self._running = False
        self._stopping = False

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
            await self._queue.put((None, None))
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        self._running = False
        logger.info("Очередь загрузок остановлена")

    async def _worker_loop(self, idx: int) -> None:
        logger.debug("worker %s запущен", idx)
        while True:
            fn, fut = await self._queue.get()
            try:
                if fn is None:
                    return
                loop = asyncio.get_running_loop()
                result = await loop.run_in_executor(None, fn)
                if fut is not None and not fut.done():
                    fut.set_result(result)
            except Exception as e:
                if fut is not None and not fut.done():
                    fut.set_exception(e)
            finally:
                self._queue.task_done()

    async def submit(self, fn: Callable[[], T]) -> T:
        if not self._running or self._stopping:
            raise RuntimeError("download queue is stopped")
        if self._queue.full():
            raise OverflowError("download queue is full")
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[T] = loop.create_future()
        await self._queue.put((fn, fut))
        return await fut
