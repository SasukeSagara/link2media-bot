"""Типизированные ошибки application-слоя и маппинг в user-facing тексты."""

from __future__ import annotations


class DownloadError(Exception):
    """Базовая ошибка сценария скачивания."""


class QueueOverloadedError(DownloadError):
    """Очередь загрузок переполнена."""


class QueueStoppedError(DownloadError):
    """Очередь загрузок остановлена."""


class DownloadTimeoutError(DownloadError):
    """Истёк тайм-аут операции скачивания."""


class ExtractionError(DownloadError):
    """Не удалось извлечь или скачать контент по ссылке."""


class NetworkError(DownloadError):
    """Сетевой сбой при обращении к внешнему источнику."""


class SourceUnsupportedError(DownloadError):
    """Источник/ссылка не поддерживается извлекателем."""


class FileTooLargeError(DownloadError):
    """Файл превышает лимит платформы."""
