"""Порядок resolve_media_cache_hit с учётом prefer_video_note."""

from app.infrastructure.media_cache import (
    MEDIA_CACHE_PROFILE_GALLERY,
    MEDIA_CACHE_PROFILE_VIDEO,
    MEDIA_CACHE_PROFILE_VIDEO_NOTE,
    MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
    media_url_fingerprint,
    resolve_media_cache_hit,
)
from app.infrastructure.media_cache.repository import SqliteMediaFileCacheRepository

_URL = "https://example.com/tiktok/abc"


def _repo() -> SqliteMediaFileCacheRepository:
    return SqliteMediaFileCacheRepository(":memory:")


def _h() -> str:
    return media_url_fingerprint(_URL)


def test_resolve_prefers_video_note_when_user_wants_note() -> None:
    r = _repo()
    pv = "1"
    h = _h()
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO, pv, ("vid",))
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO_NOTE, pv, ("note",))
    hit = resolve_media_cache_hit(
        r, _URL, pv, prefer_video_note=True
    )
    assert hit is not None
    assert hit.profile == MEDIA_CACHE_PROFILE_VIDEO_NOTE
    assert hit.file_ids == ("note",)


def test_resolve_ignores_note_when_user_wants_plain_video() -> None:
    r = _repo()
    pv = "1"
    h = _h()
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO, pv, ("vid",))
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO_NOTE, pv, ("note",))
    hit = resolve_media_cache_hit(
        r, _URL, pv, prefer_video_note=False
    )
    assert hit is not None
    assert hit.profile == MEDIA_CACHE_PROFILE_VIDEO
    assert hit.file_ids == ("vid",)


def test_resolve_no_plain_video_if_only_note_and_user_wants_plain() -> None:
    r = _repo()
    pv = "1"
    r.put(_h(), MEDIA_CACHE_PROFILE_VIDEO_NOTE, pv, ("note",))
    hit = resolve_media_cache_hit(
        r, _URL, pv, prefer_video_note=False
    )
    assert hit is None


def test_resolve_note_user_falls_back_to_plain_video() -> None:
    r = _repo()
    pv = "1"
    r.put(_h(), MEDIA_CACHE_PROFILE_VIDEO, pv, ("vid",))
    hit = resolve_media_cache_hit(
        r, _URL, pv, prefer_video_note=True
    )
    assert hit is not None
    assert hit.profile == MEDIA_CACHE_PROFILE_VIDEO


def test_resolve_gallery_multi_first_regardless_of_note_pref() -> None:
    r = _repo()
    pv = "1"
    h = _h()
    r.put(h, MEDIA_CACHE_PROFILE_GALLERY, pv, ("p1", "p2"))
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO_NOTE, pv, ("note",))
    for want_note in (True, False):
        hit = resolve_media_cache_hit(
            r, _URL, pv, prefer_video_note=want_note
        )
        assert hit is not None
        assert hit.profile == MEDIA_CACHE_PROFILE_GALLERY
        assert hit.file_ids == ("p1", "p2")


def test_resolve_note_user_order_includes_fallback_before_plain_video() -> None:
    r = _repo()
    pv = "1"
    h = _h()
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO, pv, ("vid",))
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK, pv, ("fb",))
    hit = resolve_media_cache_hit(
        r, _URL, pv, prefer_video_note=True
    )
    assert hit is not None
    assert hit.profile == MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK
    assert hit.file_ids == ("fb",)


def test_resolve_repo_none() -> None:
    assert (
        resolve_media_cache_hit(
            None, _URL, "1", prefer_video_note=True
        )
        is None
    )


def test_resolve_plain_user_single_gallery_before_miss_video_note_only() -> None:
    r = _repo()
    pv = "1"
    h = _h()
    r.put(h, MEDIA_CACHE_PROFILE_GALLERY, pv, ("only",))
    r.put(h, MEDIA_CACHE_PROFILE_VIDEO_NOTE, pv, ("note",))
    hit = resolve_media_cache_hit(r, _URL, pv, prefer_video_note=False)
    assert hit is not None
    assert hit.profile == MEDIA_CACHE_PROFILE_GALLERY
    assert hit.file_ids == ("only",)


def test_resolve_includes_caption_from_cache_row() -> None:
    r = _repo()
    pv = "1"
    h = _h()
    r.put(
        h,
        MEDIA_CACHE_PROFILE_VIDEO,
        pv,
        ("vid",),
        caption="Реальная подпись поста",
    )
    hit = resolve_media_cache_hit(r, _URL, pv, prefer_video_note=False)
    assert hit is not None
    assert hit.caption == "Реальная подпись поста"
