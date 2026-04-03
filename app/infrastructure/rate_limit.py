"""Ограничение частоты запросов на пользователя (скользящее окно)."""

from __future__ import annotations

import asyncio
import time


class SlidingWindowRateLimiter:
    def __init__(self, *, max_requests: int, window_sec: float) -> None:
        self._max = max_requests
        self._window = window_sec
        self._by_user: dict[int, list[float]] = {}
        self._lock = asyncio.Lock()

    async def allow(self, user_id: int) -> bool:
        async with self._lock:
            now = time.monotonic()
            cutoff = now - self._window
            arr = self._by_user.setdefault(user_id, [])
            arr[:] = [t for t in arr if t >= cutoff]
            if len(arr) >= self._max:
                return False
            arr.append(now)
            return True
