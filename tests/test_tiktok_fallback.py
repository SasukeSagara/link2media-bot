"""Тесты хелперов TikTok fallback (без сети)."""

from app.infrastructure.downloader.tiktok_fallback import (
    _extract_tiktok_video_desc_from_html,
    build_video_meta_with_tiktok_page_html,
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


def test_build_video_meta_with_tiktok_page_html_prefers_dom() -> None:
    html = (
        '<div data-e2e="video-desc">'
        "<span>Строка A</span><br><span>Строка B</span>"
        "</div>"
    )
    meta = build_video_meta_with_tiktok_page_html(
        {"title": "t", "description": "одна строка без переносов", "uploader": "u"},
        html,
    )
    assert meta.caption is not None
    assert "\n" in meta.caption
    assert "Строка A" in meta.caption


def test_extract_tiktok_video_desc_from_html_br_to_newlines() -> None:
    """В DOM TikTok переносы задаёт <br>, не \\n в JSON."""
    sample = (
        '<div data-e2e="video-desc" class="DivDescriptionContentContainer">'
        '<span data-e2e="desc-span-0">Строка один</span><br>'
        '<span data-e2e="desc-span-1"></span><br>'
        '<span data-e2e="desc-span-2">Строка три</span>'
        "</div>"
    )
    out = _extract_tiktok_video_desc_from_html(sample)
    assert out is not None
    assert "\n" in out
    assert "Строка один" in out
    assert "Строка три" in out


def test_is_tiktok_photo_url() -> None:
    assert is_tiktok_photo_url(
        "https://www.tiktok.com/@x/photo/7623027607549857045"
    )
    assert not is_tiktok_photo_url(
        "https://www.tiktok.com/@x/video/7623027607549857045"
    )
