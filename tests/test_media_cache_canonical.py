"""Ключ кеша: TikTok /photo/ и /video/ с тем же id совпадают."""

from app.infrastructure.media_cache.canonical import canonical_media_url, media_url_fingerprint


def test_tiktok_photo_and_video_same_id_share_cache_key() -> None:
    photo = "https://www.tiktok.com/@user/photo/7623027607549857045"
    video = "https://www.tiktok.com/@user/video/7623027607549857045"
    assert canonical_media_url(photo) == canonical_media_url(video)
    assert media_url_fingerprint(photo) == media_url_fingerprint(video)


def test_tiktok_m_host_normalized_like_www() -> None:
    a = "https://m.tiktok.com/@u/video/123"
    b = "https://www.tiktok.com/@u/video/123"
    assert canonical_media_url(a) == canonical_media_url(b)
