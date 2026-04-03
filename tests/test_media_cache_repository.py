import json

from app.infrastructure.media_cache.repository import SqliteMediaFileCacheRepository


def test_media_cache_put_get_delete() -> None:
    r = SqliteMediaFileCacheRepository(":memory:")
    assert r.get("h1", "video", "1") is None
    r.put("h1", "video", "1", ("fid_a",))
    e = r.get("h1", "video", "1")
    assert e is not None
    assert e.file_ids == ["fid_a"]
    assert e.caption is None
    r.delete("h1", "video", "1")
    assert r.get("h1", "video", "1") is None


def test_media_cache_gallery_stores_multiple_file_ids() -> None:
    r = SqliteMediaFileCacheRepository(":memory:")
    ids = ("AgAAA1", "AgAAA2", "AgAAA3")
    r.put("h2", "gallery", "1", ids)
    e = r.get("h2", "gallery", "1")
    assert e is not None
    assert e.file_ids == list(ids)
    assert r.get("h2", "video", "1") is None


def test_media_cache_caption_roundtrip() -> None:
    r = SqliteMediaFileCacheRepository(":memory:")
    r.put(
        "h3",
        "video",
        "1",
        ("fid",),
        caption="Полный текст\nподписи из TikTok",
    )
    e = r.get("h3", "video", "1")
    assert e is not None
    assert e.file_ids == ["fid"]
    assert e.caption == "Полный текст\nподписи из TikTok"


def test_media_cache_legacy_description_falls_back_to_caption() -> None:
    """Старые строки с заполненным только description (VideoMeta) читаются как caption."""
    r = SqliteMediaFileCacheRepository(":memory:")
    assert r._hold is not None
    payload = json.dumps(["fid_legacy"])
    r._hold.execute(
        """
        INSERT INTO media_file_cache (
            url_hash, delivery_profile, pipeline_version,
            file_ids_json, description, caption_text
        )
        VALUES ('hlegacy', 'video', '1', ?, 'только старый description', NULL)
        """,
        (payload,),
    )
    r._hold.commit()
    e = r.get("hlegacy", "video", "1")
    assert e is not None
    assert e.caption == "только старый description"
