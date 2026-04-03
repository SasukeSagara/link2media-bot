from app.infrastructure.media_cache.repository import SqliteMediaFileCacheRepository


def test_media_cache_put_get_delete() -> None:
    r = SqliteMediaFileCacheRepository(":memory:")
    assert r.get("h1", "video", "1") is None
    r.put("h1", "video", "1", ("fid_a",))
    assert r.get("h1", "video", "1") == ["fid_a"]
    r.delete("h1", "video", "1")
    assert r.get("h1", "video", "1") is None


def test_media_cache_gallery_stores_multiple_file_ids() -> None:
    r = SqliteMediaFileCacheRepository(":memory:")
    ids = ("AgAAA1", "AgAAA2", "AgAAA3")
    r.put("h2", "gallery", "1", ids)
    assert r.get("h2", "gallery", "1") == list(ids)
    assert r.get("h2", "video", "1") is None
