"""Тесты хелперов TikTok fallback (без сети)."""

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
    """Синтетический challenge: SHA256(a || str(i)) == digest в v.c."""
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


def test_build_video_meta_video_desc_beats_longer_desc_spans_elsewhere() -> None:
    """Не подменять подпись видео чужими desc-span из рекомендаций (раньше брался max по длине)."""
    noise = "другой пост " * 80
    html = (
        '<div data-e2e="video-desc"><span>Описание ролика</span></div>'
        f'<div class="recommend"><span data-e2e="desc-span-0">{noise}</span><br/>'
        '<span data-e2e="desc-span-1">ещё строка</span></div>'
    )
    meta = build_video_meta_with_tiktok_page_html(
        {"title": "t", "description": "из yt-dlp", "uploader": "u"},
        html,
    )
    assert meta.caption is not None
    assert "Описание ролика" in meta.caption
    assert "другой пост" not in meta.caption


def test_build_video_meta_with_tiktok_desc_spans_without_desc_div() -> None:
    """SSR без контейнера video-desc — только desc-span-* и <br> (типично для photo)."""
    html = (
        "<html><body>"
        '<span data-e2e="desc-span-0">Первая строка</span><br/>'
        '<span data-e2e="desc-span-1"></span><br/>'
        '<span data-e2e="desc-span-2">Третья строка</span>'
        "</body></html>"
    )
    meta = build_video_meta_with_tiktok_page_html(
        {"title": "t", "description": "всё в одну строку из JSON", "uploader": "u"},
        html,
    )
    assert meta.caption is not None
    assert "\n" in meta.caption
    assert "Первая строка" in meta.caption
    assert "Третья строка" in meta.caption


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
    assert is_tiktok_photo_url("https://www.tiktok.com/@x/photo/7623027607549857045")
    assert not is_tiktok_photo_url(
        "https://www.tiktok.com/@x/video/7623027607549857045"
    )


def test_extract_tiktok_photo_media_display_image_carousel() -> None:
    """Web отдаёт displayImage.urlList; все слайды должны попасть в список."""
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
    """Все вложенные imagePost сливаем; одинаковый путь — один слайд."""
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
    """Два imagePost одной длины: первый только с одним URL, второй с двумя — раньше брался только первый массив."""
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
    """Разметка Swiper в DOM: несколько слайдов, дубликаты loop — один URL на кадр."""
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
    """Если в JSON один слайд, остальные URL могут быть только в сыром HTML."""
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
