from app.domain.video_meta import build_video_meta


def test_build_video_meta_prefers_description_first_line_for_title() -> None:
    meta = build_video_meta(
        {
            "title": "TikTok video #12345",
            "description": "Мой заголовок\nПодробности",
            "uploader": "author1",
            "duration": 75,
        }
    )
    assert meta.title == "Мой заголовок"
    assert meta.description is not None
    assert meta.caption is not None
