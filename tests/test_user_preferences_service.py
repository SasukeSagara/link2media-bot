from app.application.user_preferences_service import UserPreferencesService
from app.config import get_settings
from app.domain.user_preferences import UserPreferences
from app.infrastructure.user_preferences.sqlite_repository import (
    SQLiteUserPreferencesRepository,
)


def test_effective_preferences_merge_with_defaults(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("SEND_ORIGINAL_CAPTION", "false")
    monkeypatch.setenv("SEND_ORIGINAL_LINK", "true")
    monkeypatch.setenv("PREFER_VIDEO_NOTE", "true")
    monkeypatch.setenv("DEFAULT_LOCALE", "en")
    monkeypatch.setenv("SUPPORTED_LOCALES", "en,ru")
    monkeypatch.setenv("USER_PREFS_DB_PATH", str(tmp_path / "prefs.sqlite3"))
    get_settings.cache_clear()
    settings = get_settings()
    repo = SQLiteUserPreferencesRepository(settings.user_prefs_db_path)
    svc = UserPreferencesService(repo, settings)

    effective = svc.get_effective(1001)
    assert effective.send_original_caption is False
    assert effective.send_original_link is True
    assert effective.prefer_video_note is True
    assert effective.language_code == "en"

    repo.upsert(
        UserPreferences(
            user_id=1001,
            send_original_caption=True,
            send_original_link=False,
        )
    )
    effective2 = svc.get_effective(1001)
    assert effective2.send_original_caption is True
    assert effective2.send_original_link is False
    assert effective2.prefer_video_note is True
    assert effective2.language_code == "en"


def test_toggle_and_reset_overrides(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("SEND_ORIGINAL_CAPTION", "false")
    monkeypatch.setenv("SEND_ORIGINAL_LINK", "false")
    monkeypatch.setenv("PREFER_VIDEO_NOTE", "false")
    monkeypatch.setenv("DEFAULT_LOCALE", "en")
    monkeypatch.setenv("SUPPORTED_LOCALES", "en,ru")
    monkeypatch.setenv("USER_PREFS_DB_PATH", str(tmp_path / "prefs.sqlite3"))
    get_settings.cache_clear()
    settings = get_settings()
    repo = SQLiteUserPreferencesRepository(settings.user_prefs_db_path)
    svc = UserPreferencesService(repo, settings)

    s1 = svc.toggle_send_original_caption(1010)
    assert s1.send_original_caption is True
    s2 = svc.toggle_send_original_link(1010)
    assert s2.send_original_link is True
    s3 = svc.toggle_prefer_video_note(1010)
    assert s3.prefer_video_note is True
    s4 = svc.reset_overrides(1010)
    assert s4.send_original_caption is False
    assert s4.send_original_link is False
    assert s4.prefer_video_note is False
    assert s4.language_code == "en"


def test_resolve_locale_priority(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("DEFAULT_LOCALE", "en")
    monkeypatch.setenv("SUPPORTED_LOCALES", "en,ru")
    monkeypatch.setenv("USER_PREFS_DB_PATH", str(tmp_path / "prefs.sqlite3"))
    get_settings.cache_clear()
    settings = get_settings()
    repo = SQLiteUserPreferencesRepository(settings.user_prefs_db_path)
    svc = UserPreferencesService(repo, settings)

    assert svc.resolve_locale(2001, "ru-RU") == "ru"
    assert svc.resolve_locale(2001, "de-DE") == "en"

    svc.set_language_override(2001, "ru")
    assert svc.resolve_locale(2001, "en-US") == "ru"

    svc.reset_language_override(2001)
    assert svc.resolve_locale(2001, "en-US") == "en"
