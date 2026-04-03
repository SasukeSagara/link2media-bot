"""Счётчики и гистограммы Prometheus для сценариев скачивания."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

# Префикс ttd_ — «TG TikTok downloader», избегаем коллизий в общем scraper-е.
_downloads = Counter(
    "ttd_downloads_completed_total",
    "Завершённые попытки скачивания по запросу пользователя (чат или inline).",
    labelnames=("flow", "result", "reason"),
)

_duration = Histogram(
    "ttd_download_duration_seconds",
    "Длительность обработки запроса пользователя до финального исхода.",
    labelnames=("flow", "result"),
    buckets=(0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, float("inf")),
)


def record_user_download_outcome(
    *,
    flow: str,
    success: bool,
    reason: str,
    duration_sec: float,
) -> None:
    """Фиксирует итог одного пользовательского сценария (после ответа или отказа)."""
    result = "success" if success else "failure"
    r = reason if reason else ("ok" if success else "unknown")
    _downloads.labels(flow=flow, result=result, reason=r).inc()
    _duration.labels(flow=flow, result=result).observe(max(0.0, duration_sec))
