"""Unified logic for reading cached file_id by URL (chat and inline)."""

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
    """Profile, file_id, and stored caption (as VideoMeta.caption)."""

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
    Choose cache record for chat and inline with prefer_video_note applied.

    Gallery (carousel) profile is shared. For one mp4, cache can contain
    video / video_note / video_note_fallback profiles at once; selection
    depends on user preference.

    With prefer_video_note=True: gallery >=2 -> video_note -> fallback video
    after note rejection -> regular video -> single-photo gallery.

    With prefer_video_note=False: gallery >=2 -> regular video -> single-photo gallery;
    note and note-fallback cache entries are ignored (new regular video
    upload is required).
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
