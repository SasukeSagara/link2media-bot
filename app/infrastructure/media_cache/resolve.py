"""Единая логика чтения кеша file_id по URL (чат и inline)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.infrastructure.media_cache.canonical import media_url_fingerprint

MEDIA_CACHE_PROFILE_VIDEO = "video"
MEDIA_CACHE_PROFILE_GALLERY = "gallery"
MEDIA_CACHE_PROFILE_VIDEO_NOTE = "video_note"
MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK = "video_note_fallback_video"


@dataclass(frozen=True)
class MediaCacheHit:
    """Профиль, file_id и сохранённая подпись (как VideoMeta.caption)."""

    profile: str
    file_ids: tuple[str, ...]
    caption: str | None = None


def resolve_media_cache_hit(
    repo: Any,
    url: str,
    pipeline_version: str,
    *,
    prefer_video_note: bool,
) -> MediaCacheHit | None:
    """
    Выбор записи кеша для чата и inline с учётом prefer_video_note.

    Галерея (карусель) одна и та же для всех. Для одного mp4 в кеше могут
    сосуществовать профили video / video_note / video_note_fallback — какой
    брать, зависит от настроек пользователя.

    При prefer_video_note=True: галерея ≥2 → video_note → fallback-видео
    после отказа кружка → обычное видео → галерея из одного фото.

    При prefer_video_note=False: галерея ≥2 → обычное видео → галерея ×1;
    кружок и fallback-кружка в кеше не используются (нужна новая загрузка
    как обычного видео).
    """
    if repo is None:
        return None
    h = media_url_fingerprint(url)

    def get(profile: str):
        rec = repo.get(h, profile, pipeline_version)
        if rec is None or not rec.file_ids:
            return None
        return rec

    gv = get(MEDIA_CACHE_PROFILE_GALLERY)
    vv = get(MEDIA_CACHE_PROFILE_VIDEO)
    vn = get(MEDIA_CACHE_PROFILE_VIDEO_NOTE)
    vfb = get(MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK)

    if gv and len(gv.file_ids) >= 2:
        return MediaCacheHit(
            MEDIA_CACHE_PROFILE_GALLERY,
            tuple(gv.file_ids),
            gv.caption,
        )

    if prefer_video_note:
        if vn and len(vn.file_ids) == 1:
            return MediaCacheHit(
                MEDIA_CACHE_PROFILE_VIDEO_NOTE,
                tuple(vn.file_ids),
                vn.caption,
            )
        if vfb and len(vfb.file_ids) == 1:
            return MediaCacheHit(
                MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
                tuple(vfb.file_ids),
                vfb.caption,
            )
        if vv and len(vv.file_ids) == 1:
            return MediaCacheHit(
                MEDIA_CACHE_PROFILE_VIDEO,
                tuple(vv.file_ids),
                vv.caption,
            )
        if gv and len(gv.file_ids) == 1:
            return MediaCacheHit(
                MEDIA_CACHE_PROFILE_GALLERY,
                tuple(gv.file_ids),
                gv.caption,
            )
        return None

    if vv and len(vv.file_ids) == 1:
        return MediaCacheHit(
            MEDIA_CACHE_PROFILE_VIDEO,
            tuple(vv.file_ids),
            vv.caption,
        )
    if gv and len(gv.file_ids) == 1:
        return MediaCacheHit(
            MEDIA_CACHE_PROFILE_GALLERY,
            tuple(gv.file_ids),
            gv.caption,
        )
    return None
