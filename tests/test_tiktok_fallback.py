"""Тесты хелперов TikTok fallback (без сети)."""

from app.infrastructure.downloader.tiktok_fallback import (
    is_tiktok_photo_url,
    tiktok_photo_url_to_video_url,
)


def test_tiktok_photo_url_to_video_url_replaces_segment() -> None:
    u = "https://www.tiktok.com/@vanspowdercoating/photo/7623027607549857045"
    assert tiktok_photo_url_to_video_url(u) == (
        "https://www.tiktok.com/@vanspowdercoating/video/7623027607549857045"
    )


def test_tiktok_photo_url_to_video_url_preserves_query() -> None:
    u = "https://www.tiktok.com/@x/photo/123?is_from_webapp=1"
    assert "video/123" in tiktok_photo_url_to_video_url(u)
    assert "is_from_webapp=1" in tiktok_photo_url_to_video_url(u)


def test_tiktok_photo_url_to_video_url_nonphoto_unchanged() -> None:
    u = "https://www.tiktok.com/@x/video/7623027607549857045"
    assert tiktok_photo_url_to_video_url(u) == u


def test_is_tiktok_photo_url() -> None:
    assert is_tiktok_photo_url(
        "https://www.tiktok.com/@x/photo/7623027607549857045"
    )
    assert not is_tiktok_photo_url(
        "https://www.tiktok.com/@x/video/7623027607549857045"
    )
