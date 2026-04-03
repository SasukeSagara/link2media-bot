"""Строки интерфейса приложения (JSON-локали), не привязаны к Telegram API."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.application.errors import (
    CircuitOpenError,
    DownloadError,
    DownloadTimeoutError,
    ExtractionError,
    FileTooLargeError,
    NetworkError,
    QueueOverloadedError,
    QueueStoppedError,
    SourceUnsupportedError,
    UserPendingLimitError,
)

_LOCALES_DIR = Path(__file__).resolve().parent / "locales"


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


def effective_locale_for_telegram_user(telegram_language_code: str | None) -> str:
    """Локаль UI для пользователя без сохранённых prefs (отказ в доступе и т.п.)."""
    from app.config import get_settings

    settings = get_settings()
    supported = settings.supported_locales
    cand = normalize_locale_code(telegram_language_code)
    if cand and cand in supported:
        return cand
    d = normalize_locale_code(settings.default_locale) or "en"
    if d in supported:
        return d
    return sorted(supported)[0] if supported else "en"


def _ru_files_word_plural_key(n: int) -> str:
    """Ключ messages.* для формы слова «файл» (рус. правила 1/2–4/5+)."""
    n_abs = abs(int(n)) % 100
    if 11 <= n_abs <= 14:
        return "files_word_many"
    n1 = n_abs % 10
    if n1 == 1:
        return "files_word_one"
    if 2 <= n1 <= 4:
        return "files_word_few"
    return "files_word_many"


def inline_gallery_hint_title(locale: str, count: int) -> str:
    """Заголовок inline-подсказки для альбома (корректное склонение для ru)."""
    loc = normalize_locale_code(locale) or "en"
    if count == 1:
        return t(loc, "inline_gallery_title_one")
    if loc == "ru":
        wkey = _ru_files_word_plural_key(count)
        word = t("ru", wkey)
        return t("ru", "inline_gallery_title_album", count=count, word=word)
    return t(loc, "inline_gallery_title_many", count=count)


def inline_gallery_hint_description(locale: str, count: int) -> str:
    loc = normalize_locale_code(locale) or "en"
    if count == 1:
        return t(loc, "inline_gallery_desc_one")
    return t(loc, "inline_gallery_desc_many")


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
    if isinstance(exc, UserPendingLimitError):
        return t(locale, "err_user_pending_limit")
    if isinstance(exc, CircuitOpenError):
        return t(locale, "err_circuit_open")
    if isinstance(exc, ExtractionError):
        return t(locale, "err_extraction")
    if isinstance(exc, DownloadError):
        return t(locale, "err_generic")
    return t(locale, "err_generic")
