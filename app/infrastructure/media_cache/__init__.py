"""Telegram file_id cache by canonical URL and delivery profile."""

from __future__ import annotations

from app.infrastructure.media_cache.canonical import media_url_fingerprint
from app.infrastructure.media_cache.repository import SqliteMediaFileCacheRepository
from app.infrastructure.media_cache.resolve import (
    MEDIA_CACHE_PROFILE_GALLERY,
    MEDIA_CACHE_PROFILE_VIDEO,
    MEDIA_CACHE_PROFILE_VIDEO_NOTE,
    MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
    MediaCacheHit,
    resolve_media_cache_hit,
)

__all__ = [
    "MEDIA_CACHE_PROFILE_GALLERY",
    "MEDIA_CACHE_PROFILE_VIDEO",
    "MEDIA_CACHE_PROFILE_VIDEO_NOTE",
    "MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK",
    "MediaCacheHit",
    "SqliteMediaFileCacheRepository",
    "media_url_fingerprint",
    "resolve_media_cache_hit",
]
