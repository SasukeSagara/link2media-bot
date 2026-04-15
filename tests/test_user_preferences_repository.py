from app.domain.user_preferences import UserPreferences
from app.infrastructure.user_preferences.sqlite_repository import (
    SQLiteUserPreferencesRepository,
)


def test_sqlite_repository_upsert_get_delete(tmp_path) -> None:
    repo = SQLiteUserPreferencesRepository(str(tmp_path / "prefs.sqlite3"))
    user_id = 4242

    empty = repo.get(user_id)
    assert empty.user_id == user_id
    assert empty.send_original_caption is None
    assert empty.send_original_link is None
    assert empty.prefer_video_note is None
    assert empty.language_code is None

    repo.upsert(
        UserPreferences(
            user_id=user_id,
            send_original_caption=True,
            send_original_link=False,
            prefer_video_note=False,
            language_code="ru",
        )
    )
    loaded = repo.get(user_id)
    assert loaded.send_original_caption is True
    assert loaded.send_original_link is False
    assert loaded.prefer_video_note is False
    assert loaded.language_code == "ru"

    repo.delete(user_id)
    after_delete = repo.get(user_id)
    assert after_delete.send_original_caption is None
    assert after_delete.send_original_link is None
    assert after_delete.prefer_video_note is None
    assert after_delete.language_code is None
