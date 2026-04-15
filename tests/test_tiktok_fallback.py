"""Tests for TikTok fallback helpers (no network)."""

import base64
import hashlib
import json

from app.infrastructure.downloader.tiktok_fallback import (
    _extract_swiper_slide_image_urls,
    _extract_tiktok_photo_media,
    _extract_tiktok_video_desc_from_html,
    _merge_slide_url_lists,
    _pick_richest_html_for_meta,
    _tiktok_photo_alt_url_from_video_page_url,
    _tiktok_seo_canonical_url,
    build_video_meta_with_tiktok_page_html,
    is_tiktok_photo_url,
    tiktok_photo_url_to_video_url,
)
from app.infrastructure.downloader.tiktok_http import solve_tiktok_waf_challenge_cookies


def test_solve_tiktok_waf_challenge_cookies_finds_counter() -> None:
    """Synthetic challenge: SHA256(a || str(i)) == digest in v.c."""
    a = b"probe-waf"
    want_i = 707
    base = hashlib.sha256(a)
    h = base.copy()
    h.update(str(want_i).encode())
    dig = h.digest()
    inner = {
        "v": {
            "a": base64.b64encode(a).decode(),
            "c": base64.b64encode(dig).decode(),
        },
        "s": "x",
    }
    cs_b64 = base64.b64encode(
        json.dumps(inner, separators=(",", ":")).encode()
    ).decode()
    html = (
        f"<body>Please wait...<p id=\"cs\" class=\"{cs_b64}\"></p>"
        "<p id=\"wci\" class=\"_wafchallengeid\"></p></body>"
    )
    ck = solve_tiktok_waf_challenge_cookies(html)
    assert ck is not None
    outer = json.loads(base64.b64decode(ck["_wafchallengeid"]))
    assert outer.get("d") == base64.b64encode(str(want_i).encode()).decode()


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


def test_merge_slide_url_lists_order_and_dedup() -> None:
    a = ["https://x/1.jpg", "https://x/2.jpg"]
    b = ["https://x/2.jpg", "https://x/3.jpg"]
    assert _merge_slide_url_lists(a, b) == [
        "https://x/1.jpg",
        "https://x/2.jpg",
        "https://x/3.jpg",
    ]


def test_tiktok_photo_alt_url_from_video_page_url() -> None:
    v = "https://www.tiktok.com/@u/video/123"
    assert _tiktok_photo_alt_url_from_video_page_url(v) == (
        "https://www.tiktok.com/@u/photo/123"
    )
    assert _tiktok_photo_alt_url_from_video_page_url("https://example.com/x") is None


def test_tiktok_seo_canonical_url_reads_universal_data() -> None:
    scope = {
        "seo.abtest": {
            "canonical": "https://www.tiktok.com/@a/video/999?_t=1",
        }
    }
    blob = {"__DEFAULT_SCOPE__": scope}
    html = (
        '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
        f"{json.dumps(blob)}"
        "</script>"
    )
    assert _tiktok_seo_canonical_url(html) == "https://www.tiktok.com/@a/video/999?_t=1"


def test_pick_richest_html_for_meta_prefers_marker_and_length() -> None:
    short = "<html>x</html>"
    long_plain = "y" * 5000
    with_desc = "<html>" + "p" * 100 + '<div data-e2e="video-desc">c</div>'
    assert _pick_richest_html_for_meta(short, long_plain, with_desc) == with_desc


def test_build_video_meta_with_tiktok_page_html_prefers_dom() -> None:
    html = (
        '<div data-e2e="video-desc">'
        "<span>Line A</span><br><span>Line B</span>"
        "</div>"
    )
    meta = build_video_meta_with_tiktok_page_html(
        {"title": "t", "description": "one line without breaks", "uploader": "u"},
        html,
    )
    assert meta.caption is not None
    assert "\n" in meta.caption
    assert "Line A" in meta.caption


def test_build_video_meta_video_desc_beats_longer_desc_spans_elsewhere() -> None:
    """Do not replace video caption with unrelated recommendation desc-span text."""
    noise = "another post " * 80
    html = (
        '<div data-e2e="video-desc"><span>Video caption</span></div>'
        f'<div class="recommend"><span data-e2e="desc-span-0">{noise}</span><br/>'
        '<span data-e2e="desc-span-1">another line</span></div>'
    )
    meta = build_video_meta_with_tiktok_page_html(
        {"title": "t", "description": "from yt-dlp", "uploader": "u"},
        html,
    )
    assert meta.caption is not None
    assert "Video caption" in meta.caption
    assert "another post" not in meta.caption


def test_build_video_meta_with_tiktok_desc_spans_without_desc_div() -> None:
    """SSR without video-desc container: desc-span-* and <br> only (typical for photo)."""
    html = (
        "<html><body>"
        '<span data-e2e="desc-span-0">First line</span><br/>'
        '<span data-e2e="desc-span-1"></span><br/>'
        '<span data-e2e="desc-span-2">Third line</span>'
        "</body></html>"
    )
    meta = build_video_meta_with_tiktok_page_html(
        {"title": "t", "description": "everything in one JSON line", "uploader": "u"},
        html,
    )
    assert meta.caption is not None
    assert "\n" in meta.caption
    assert "First line" in meta.caption
    assert "Third line" in meta.caption


def test_extract_tiktok_video_desc_from_html_br_to_newlines() -> None:
    """In TikTok DOM line breaks are defined by <br>, not \\n from JSON."""
    sample = (
        '<div data-e2e="video-desc" class="DivDescriptionContentContainer">'
        '<span data-e2e="desc-span-0">Line one</span><br>'
        '<span data-e2e="desc-span-1"></span><br>'
        '<span data-e2e="desc-span-2">Line three</span>'
        "</div>"
    )
    out = _extract_tiktok_video_desc_from_html(sample)
    assert out is not None
    assert "\n" in out
    assert "Line one" in out
    assert "Line three" in out


def test_is_tiktok_photo_url() -> None:
    assert is_tiktok_photo_url("https://www.tiktok.com/@x/photo/7623027607549857045")
    assert not is_tiktok_photo_url(
        "https://www.tiktok.com/@x/video/7623027607549857045"
    )


def test_extract_tiktok_photo_media_display_image_carousel() -> None:
    """Web returns displayImage.urlList; all slides must be included."""
    html = r"""
    <script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">
    {
        "__DEFAULT_SCOPE__":
        {
            "webapp.video-detail":
            {
                "itemInfo":
                {
                    "itemStruct":
                    {
                        "desc": "cap",
                        "author": "user1",
                        "imagePost":
                        {
                            "images":
                            [
                                {
                                    "displayImage":
                                    {
                                        "urlList":
                                        [
                                            "https://p16.example/tos-i-photomode-sg/a111~tplv-photomode-image.jpeg"
                                        ]
                                    }
                                },
                                {
                                    "displayImage":
                                    {
                                        "urlList":
                                        [
                                            "https://p16.example/tos-i-photomode-sg/a222~tplv-photomode-image.jpeg"
                                        ]
                                    }
                                },
                                {
                                    "imageURL":
                                    {
                                        "urlList":
                                        [
                                            "https://p16.example/tos-i-photomode-sg/a333~tplv-photomode-image.jpeg"
                                        ]
                                    }
                                }
                            ]
                        }
                    }
                }
            }
        }
    }
    </script>
    """
    urls, desc, uploader = _extract_tiktok_photo_media(html)
    assert len(urls) == 3
    assert "a111" in urls[0] and "a222" in urls[1] and "a333" in urls[2]
    assert desc == "cap"
    assert uploader == "user1"


def test_extract_tiktok_photo_media_merges_all_image_posts_dedupes_path() -> None:
    """Merge all nested imagePost entries; same path should map to one slide."""
    html = r"""
    <script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">
    {"a":{"imagePost":{"images":[{"imageURL":{"urlList":["https://x.example/slide1.jpeg"]}}]}},
     "b":{"imagePost":{"images":[
       {"imageURL":{"urlList":["https://x.example/slide1.jpeg"]}},
       {"imageURL":{"urlList":["https://x.example/slide2.jpeg"]}}
     ]}}}
    </script>
    """
    urls, _, _ = _extract_tiktok_photo_media(html)
    assert len(urls) == 2
    assert "slide1" in urls[0] and "slide2" in urls[1]


def test_extract_tiktok_photo_media_equal_length_prefers_merge_over_single_stale() -> None:
    """Two imagePost arrays with same length: previously only first array was used."""
    html = r"""
    <script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">
    {"stale":{"imagePost":{"images":[
      {"imageURL":{"urlList":["https://x.example/a.jpeg"]}},
      {},
      {},
      {}
    ]}},
    "good":{"imagePost":{"images":[
      {"imageURL":{"urlList":["https://x.example/a.jpeg"]}},
      {"imageURL":{"urlList":["https://x.example/b.jpeg"]}},
      {},
      {}
    ]}}}
    </script>
    """
    urls, _, _ = _extract_tiktok_photo_media(html)
    assert len(urls) == 2
    assert "a.jpeg" in urls[0] and "b.jpeg" in urls[1]


def test_extract_swiper_slide_image_urls_skips_duplicates() -> None:
    """Swiper DOM markup: multiple slides, loop duplicates -> one URL per frame."""
    html = """
    <div class="swiper-wrapper">
      <div class="swiper-slide" data-swiper-slide-index="0">
        <img src="https://p16-sign-sg.tiktokcdn.com/tos/slide-a~tplv-photomode-image.jpeg" />
      </div>
      <div class="swiper-slide swiper-slide-duplicate" data-swiper-slide-index="0">
        <img src="https://p16-sign-sg.tiktokcdn.com/tos/slide-a~tplv-photomode-image.jpeg" />
      </div>
      <div class="swiper-slide" data-swiper-slide-index="1">
        <img src="https://p16-sign-sg.tiktokcdn.com/tos/slide-b~tplv-photomode-image.jpeg" />
      </div>
    </div>
    """
    urls = _extract_swiper_slide_image_urls(html)
    assert len(urls) == 2
    assert "slide-a" in urls[0] and "slide-b" in urls[1]


def test_extract_tiktok_photo_media_photomode_regex_fills_slides() -> None:
    """If JSON has one slide, remaining URLs may exist only in raw HTML."""
    html = r"""
    <script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">
    {"__DEFAULT_SCOPE__":{"webapp.video-detail":{"itemInfo":{"itemStruct":{
      "imagePost":{"images":[
        {"imageURL":{"urlList":["https://cdn.example/tos-maliva-i-photomode-us/aaa~tplv-photomode-image.jpeg"]}}
      ]}
    }}}}}
    </script>
    <p>extra: https://cdn.example/tos-maliva-i-photomode-us/bbb~tplv-photomode-image.jpeg?x=1</p>
    """
    urls, _, _ = _extract_tiktok_photo_media(html)
    assert len(urls) == 2
    assert "aaa" in urls[0] and "bbb" in urls[1]
