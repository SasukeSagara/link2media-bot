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

    def __init__(self, worker_count: int = 2) -> None:
        self._worker_count = max(1, worker_count)
        self._queue: asyncio.Queue[
            tuple[Callable[[], Any], asyncio.Future[Any]]
        ] = asyncio.Queue()
        self._workers: list[asyncio.Task[None]] = []

    async def start(self) -> None:
        for i in range(self._worker_count):
            self._workers.append(
                asyncio.create_task(self._worker_loop(i), name=f"download-worker-{i}")
            )
        logger.info("Очередь загрузок: %s воркер(ов)", self._worker_count)

    async def stop(self) -> None:
        for t in self._workers:
            t.cancel()
        self._workers.clear()
        logger.info("Очередь загрузок остановлена")

    async def _worker_loop(self, idx: int) -> None:
        logger.debug("worker %s запущен", idx)
        while True:
            fn, fut = await self._queue.get()
            try:
                loop = asyncio.get_running_loop()
                result = await loop.run_in_executor(None, fn)
                if not fut.done():
                    fut.set_result(result)
            except Exception as e:
                if not fut.done():
                    fut.set_exception(e)
            finally:
                self._queue.task_done()

    async def submit(self, fn: Callable[[], T]) -> T:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[T] = loop.create_future()
        await self._queue.put((fn, fut))
        return await fut
