"""Prometheus counters and histograms for download flows."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

# Prefix l2m_ means "link2media", avoids collisions in shared scraper.
_downloads = Counter(
    "l2m_downloads_completed_total",
    "Completed download attempts per user request (chat or inline).",
    labelnames=("flow", "result", "reason"),
)

_duration = Histogram(
    "l2m_download_duration_seconds",
    "End-to-end duration of user request processing until final outcome.",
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
    """Record final outcome of a single user flow (after response or rejection)."""
    result = "success" if success else "failure"
    r = reason if reason else ("ok" if success else "unknown")
    _downloads.labels(flow=flow, result=result, reason=r).inc()
    _duration.labels(flow=flow, result=result).observe(max(0.0, duration_sec))
