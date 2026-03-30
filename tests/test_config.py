from app.config import get_settings


def test_parse_allowed_user_ids_from_env(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("ALLOWED_USER_IDS", "1,2;3, x")
    monkeypatch.setenv("PREFER_VIDEO_NOTE", "true")
    get_settings.cache_clear()
    s = get_settings()
    assert s.allowed_user_ids == frozenset({1, 2, 3})
    assert s.prefer_video_note is True
