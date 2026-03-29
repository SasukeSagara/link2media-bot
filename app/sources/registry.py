"""Реестр источников: более специфичные (выше priority) проверяются раньше."""

from __future__ import annotations

from app.sources.base import MediaSource
from app.sources.generic import GenericYtDlpSource
from app.sources.tiktok import TikTokSource

_SOURCES: tuple[MediaSource, ...] = (
    TikTokSource(),
    GenericYtDlpSource(),
)


def resolve_url_from_text(text: str) -> tuple[str, MediaSource] | None:
    """Находит URL и подходящий источник."""
    for src in sorted(_SOURCES, key=lambda s: s.priority, reverse=True):
        url = src.find_url_in_text(text)
        if url:
            return url, src
    return None
