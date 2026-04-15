"""Typed application-layer errors and mapping to user-facing text."""

from __future__ import annotations

from typing import ClassVar


class DownloadError(Exception):
    """Base error for download flow."""

    metric_reason: ClassVar[str] = "download_unknown"


class QueueOverloadedError(DownloadError):
    """Download queue is overloaded."""

    metric_reason = "queue_overloaded"


class QueueStoppedError(DownloadError):
    """Download queue is stopped."""

    metric_reason = "queue_stopped"


class DownloadTimeoutError(DownloadError):
    """Download operation timed out."""

    metric_reason = "download_timeout"


class ExtractionError(DownloadError):
    """Failed to extract or download content by URL."""

    metric_reason = "extraction"


class NetworkError(DownloadError):
    """Network failure when accessing external source."""

    metric_reason = "network"


class SourceUnsupportedError(DownloadError):
    """Source/URL is not supported by extractor."""

    metric_reason = "source_unsupported"


class FileTooLargeError(DownloadError):
    """File exceeds platform size limit."""

    metric_reason = "file_too_large"


class UserPendingLimitError(DownloadError):
    """Too many pending downloads for user."""

    metric_reason = "user_pending_limit"


class CircuitOpenError(DownloadError):
    """External downloader is temporarily disabled (circuit breaker)."""

    metric_reason = "circuit_open"


def download_error_metric_reason(exc: BaseException) -> str:
    """Stable metric label value (Prometheus label)."""
    if isinstance(exc, DownloadError):
        return type(exc).metric_reason
    return "unhandled"
