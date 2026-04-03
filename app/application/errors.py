"""Типизированные ошибки application-слоя и маппинг в user-facing тексты."""

from __future__ import annotations

from typing import ClassVar


class DownloadError(Exception):
    """Базовая ошибка сценария скачивания."""

    metric_reason: ClassVar[str] = "download_unknown"


class QueueOverloadedError(DownloadError):
    """Очередь загрузок переполнена."""

    metric_reason = "queue_overloaded"


class QueueStoppedError(DownloadError):
    """Очередь загрузок остановлена."""

    metric_reason = "queue_stopped"


class DownloadTimeoutError(DownloadError):
    """Истёк тайм-аут операции скачивания."""

    metric_reason = "download_timeout"


class ExtractionError(DownloadError):
    """Не удалось извлечь или скачать контент по ссылке."""

    metric_reason = "extraction"


class NetworkError(DownloadError):
    """Сетевой сбой при обращении к внешнему источнику."""

    metric_reason = "network"


class SourceUnsupportedError(DownloadError):
    """Источник/ссылка не поддерживается извлекателем."""

    metric_reason = "source_unsupported"


class FileTooLargeError(DownloadError):
    """Файл превышает лимит платформы."""

    metric_reason = "file_too_large"


class UserPendingLimitError(DownloadError):
    """Слишком много незавершённых загрузок у пользователя."""

    metric_reason = "user_pending_limit"


class CircuitOpenError(DownloadError):
    """Внешний загрузчик временно отключён (circuit breaker)."""

    metric_reason = "circuit_open"


def download_error_metric_reason(exc: BaseException) -> str:
    """Стабильная метка для метрик (Prometheus label)."""
    if isinstance(exc, DownloadError):
        return type(exc).metric_reason
    return "unhandled"
