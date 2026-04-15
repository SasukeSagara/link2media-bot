"""Source registry: more specific sources are checked first."""

from __future__ import annotations

from app.infrastructure.sources.base import MediaSource
from app.infrastructure.sources.generic import GenericYtDlpSource
from app.infrastructure.sources.tiktok import TikTokSource

_SOURCES: tuple[MediaSource, ...] = (
    TikTokSource(),
    GenericYtDlpSource(),
)


def resolve_url_from_text(text: str) -> tuple[str, MediaSource] | None:
    for src in sorted(_SOURCES, key=lambda s: s.priority, reverse=True):
        url = src.find_url_in_text(text)
        if url:
            return url, src
    return None
