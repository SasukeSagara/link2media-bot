from app.infrastructure.media_cache.canonical import (
    canonical_media_url,
    media_url_fingerprint,
    text_may_contain_incomplete_link,
)


def test_canonical_strips_utm() -> None:
    u = canonical_media_url(
        "https://Example.COM/path/?utm_source=x&foo=1&utm_medium=y&foo=2"
    )
    assert "utm_" not in u.lower()
    assert "example.com/path" in u


def test_fingerprint_stable() -> None:
    a = media_url_fingerprint("https://example.com/v?utm_source=1")
    b = media_url_fingerprint("https://example.com/v?utm_source=2")
    assert a == b


def test_text_may_contain_incomplete_link() -> None:
    assert text_may_contain_incomplete_link("check https://tiktok.com/foo")
    assert not text_may_contain_incomplete_link("hello world")
