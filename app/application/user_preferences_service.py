"""Сервис merge глобальных и пользовательских настроек."""

from __future__ import annotations

from app.config import Settings
from app.domain.ports import UserPreferencesRepository
from app.domain.user_preferences import EffectiveUserPreferences, UserPreferences


class UserPreferencesService:
    def __init__(self, repo: UserPreferencesRepository, settings: Settings) -> None:
        self._repo = repo
        self._settings = settings

    def get_effective(self, user_id: int) -> EffectiveUserPreferences:
        prefs = self._repo.get(user_id)
        return EffectiveUserPreferences(
            send_original_caption=(
                prefs.send_original_caption
                if prefs.send_original_caption is not None
                else self._settings.send_original_caption
            ),
            prefer_video_note=(
                prefs.prefer_video_note
                if prefs.prefer_video_note is not None
                else self._settings.prefer_video_note
            ),
        )

    def get_user_overrides(self, user_id: int) -> UserPreferences:
        return self._repo.get(user_id)

    def toggle_send_original_caption(self, user_id: int) -> EffectiveUserPreferences:
        current = self.get_effective(user_id)
        self._set_override(user_id, send_original_caption=not current.send_original_caption)
        return self.get_effective(user_id)

    def toggle_prefer_video_note(self, user_id: int) -> EffectiveUserPreferences:
        current = self.get_effective(user_id)
        self._set_override(user_id, prefer_video_note=not current.prefer_video_note)
        return self.get_effective(user_id)

    def reset_overrides(self, user_id: int) -> EffectiveUserPreferences:
        self._repo.delete(user_id)
        return self.get_effective(user_id)

    def _set_override(
        self,
        user_id: int,
        *,
        send_original_caption: bool | None = None,
        prefer_video_note: bool | None = None,
    ) -> None:
        current = self._repo.get(user_id)
        self._repo.upsert(
            UserPreferences(
                user_id=user_id,
                send_original_caption=(
                    send_original_caption
                    if send_original_caption is not None
                    else current.send_original_caption
                ),
                prefer_video_note=(
                    prefer_video_note
                    if prefer_video_note is not None
                    else current.prefer_video_note
                ),
            )
        )
