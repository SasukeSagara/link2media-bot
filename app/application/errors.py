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


def map_download_error_to_message(exc: Exception) -> str:
    """Преобразует внутреннюю ошибку в безопасный ответ пользователю."""
    if isinstance(exc, QueueOverloadedError):
        return "Сервис сейчас перегружен. Попробуйте через минуту."
    if isinstance(exc, QueueStoppedError):
        return "Сервис временно недоступен. Попробуйте позже."
    if isinstance(exc, DownloadTimeoutError):
        return "Не успели обработать ссылку за отведённое время."
    if isinstance(exc, NetworkError):
        return "Сетевая ошибка при загрузке. Попробуйте позже."
    if isinstance(exc, SourceUnsupportedError):
        return "Ссылка не поддерживается или недоступна для скачивания."
    if isinstance(exc, FileTooLargeError):
        return "Файл слишком большой для ограничений Telegram."
    if isinstance(exc, ExtractionError):
        return "Не удалось скачать видео. Проверьте ссылку или попробуйте позже."
    return "Ошибка при загрузке. Попробуйте позже."
