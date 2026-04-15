from app.domain.video_meta import build_video_meta


def test_build_video_meta_restores_newlines_for_numbered_tiktok_style_caption() -> None:
    """TikTok API often returns paragraph without \\n; list items merge into one line."""
    long_line = (
        "1 First paragraph ends with a period. "
        "2 Second item starts with a number and uppercase letter. "
        "3 Third item follows the same pattern."
    )
    meta = build_video_meta(
        {
            "title": "x",
            "description": long_line,
            "uploader": "u",
        }
    )
    assert meta.caption is not None
    assert "\n" in meta.caption
    assert "2 Second" in meta.caption or "\n2 " in meta.caption


def test_build_video_meta_prefers_description_first_line_for_title() -> None:
    meta = build_video_meta(
        {
            "title": "TikTok video #12345",
            "description": "My title\nDetails",
            "uploader": "author1",
            "duration": 75,
        }
    )
    assert meta.title == "My title"
    assert meta.description is not None
    assert meta.caption is not None


def test_build_video_meta_restores_checklist_and_cta_newlines() -> None:
    """Flat API description: split checklist and CTA blocks into separate lines."""
    flat = (
        "Intro line with colors ⚫ ✔️ First bullet ✔️ Second bullet "
        "Which color fits best? 👇 Comment below! 📩 DM us"
    )
    meta = build_video_meta({"title": "t", "description": flat, "uploader": "u"})
    assert meta.caption is not None
    assert meta.caption.count("\n") >= 2
    assert "✔️ First" in meta.caption
    assert "👇" in meta.caption
    assert "Comment below" in meta.caption
    assert "📩" in meta.caption
