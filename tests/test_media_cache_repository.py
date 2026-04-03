from app.infrastructure.media_cache.repository import SqliteMediaFileCacheRepository


def test_media_cache_put_get_delete() -> None:
    r = SqliteMediaFileCacheRepository(":memory:")
    assert r.get("h1", "video", "1") is None
    r.put("h1", "video", "1", ("fid_a",))
    assert r.get("h1", "video", "1") == ["fid_a"]
    r.delete("h1", "video", "1")
    assert r.get("h1", "video", "1") is None
