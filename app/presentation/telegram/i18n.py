"""Загрузка i18n-локалей из JSON-файлов."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.application.errors import (
    DownloadError,
    DownloadTimeoutError,
    ExtractionError,
    FileTooLargeError,
    NetworkError,
    QueueOverloadedError,
    QueueStoppedError,
    SourceUnsupportedError,
)

_LOCALES_DIR = Path(__file__).with_name("locales")


def normalize_locale_code(value: str | None) -> str | None:
    if value is None:
        return None
    out = str(value).strip().lower().replace("_", "-")
    if not out:
        return None
    return out.split("-", 1)[0]


@lru_cache(maxsize=1)
def _load_locales() -> dict[str, dict[str, Any]]:
    locales: dict[str, dict[str, Any]] = {}
    if not _LOCALES_DIR.exists():
        return locales
    for path in sorted(_LOCALES_DIR.glob("*.json")):
        code = normalize_locale_code(path.stem)
        if not code:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        messages = data.get("messages")
        if not isinstance(messages, dict):
            continue
        locales[code] = data
    return locales


def locale_label(code: str) -> tuple[str, str]:
    normalized = normalize_locale_code(code) or "en"
    locales = _load_locales()
    data = locales.get(normalized) or locales.get("en") or {}
    label = str(data.get("label") or normalized.upper())
    flag = str(data.get("flag") or "🌐")
    return (label, flag)


def available_locales() -> frozenset[str]:
    return frozenset(_load_locales().keys())


def t(locale: str, key: str, **kwargs: Any) -> str:
    normalized = normalize_locale_code(locale) or "en"
    locales = _load_locales()
    current = locales.get(normalized, {})
    fallback = locales.get("en", {})
    current_messages = current.get("messages", {})
    fallback_messages = fallback.get("messages", {})
    template = current_messages.get(key) or fallback_messages.get(key) or key
    return template.format(**kwargs) if kwargs else template


def map_download_error_to_message(exc: Exception, locale: str) -> str:
    """Текст ошибки скачивания для пользователя (ключи в locales/*.json)."""
    if isinstance(exc, QueueOverloadedError):
        return t(locale, "err_queue_overloaded")
    if isinstance(exc, QueueStoppedError):
        return t(locale, "err_queue_stopped")
    if isinstance(exc, DownloadTimeoutError):
        return t(locale, "err_download_timeout")
    if isinstance(exc, NetworkError):
        return t(locale, "err_network")
    if isinstance(exc, SourceUnsupportedError):
        return t(locale, "err_source_unsupported")
    if isinstance(exc, FileTooLargeError):
        return t(locale, "err_file_too_large_dl")
    if isinstance(exc, ExtractionError):
        return t(locale, "err_extraction")
    if isinstance(exc, DownloadError):
        return t(locale, "err_generic")
    return t(locale, "err_generic")
