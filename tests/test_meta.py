from app.domain.video_meta import build_video_meta


def test_build_video_meta_restores_newlines_for_numbered_tiktok_style_caption() -> None:
    """API TikTok часто отдаёт абзац без \\n; пункты «1 … 2 …» сливаются в одну строку."""
    long_line = (
        "1 Первый абзац с точкой в конце. "
        "2 Второй пункт начинается с цифры и заглавной буквы. "
        "3 Третий тоже так."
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
    assert "2 Второй" in meta.caption or "\n2 " in meta.caption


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


def test_build_video_meta_restores_checklist_and_cta_newlines() -> None:
    """Плоский desc из API: чеклист ✔️ и блоки «? 👇 Comment» / «! 📩» разбиваем по строкам."""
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
