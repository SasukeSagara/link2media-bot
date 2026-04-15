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
            send_original_link=(
                prefs.send_original_link
                if prefs.send_original_link is not None
                else self._settings.send_original_link
            ),
            prefer_video_note=(
                prefs.prefer_video_note
                if prefs.prefer_video_note is not None
                else self._settings.prefer_video_note
            ),
            language_code=self.resolve_locale(user_id, telegram_language_code=None),
        )

    def get_user_overrides(self, user_id: int) -> UserPreferences:
        return self._repo.get(user_id)

    def toggle_send_original_caption(self, user_id: int) -> EffectiveUserPreferences:
        current = self.get_effective(user_id)
        self._set_override(user_id, send_original_caption=not current.send_original_caption)
        return self.get_effective(user_id)

    def toggle_send_original_link(self, user_id: int) -> EffectiveUserPreferences:
        current = self.get_effective(user_id)
        self._set_override(user_id, send_original_link=not current.send_original_link)
        return self.get_effective(user_id)

    def toggle_prefer_video_note(self, user_id: int) -> EffectiveUserPreferences:
        current = self.get_effective(user_id)
        self._set_override(user_id, prefer_video_note=not current.prefer_video_note)
        return self.get_effective(user_id)

    def reset_overrides(self, user_id: int) -> EffectiveUserPreferences:
        self._repo.delete(user_id)
        return self.get_effective(user_id)

    def resolve_locale(self, user_id: int, telegram_language_code: str | None) -> str:
        prefs = self._repo.get(user_id)
        supported = self._settings.supported_locales
        default_locale = self._settings.default_locale
        if default_locale not in supported and supported:
            default_locale = sorted(supported)[0]

        user_locale = self._normalize_locale(prefs.language_code)
        if user_locale and user_locale in supported:
            return user_locale

        telegram_locale = self._normalize_locale(telegram_language_code)
        if telegram_locale and telegram_locale in supported:
            return telegram_locale
        return default_locale

    def set_language_override(self, user_id: int, language_code: str | None) -> EffectiveUserPreferences:
        normalized = self._normalize_locale(language_code)
        supported = self._settings.supported_locales
        if normalized and normalized not in supported:
            normalized = None
        self._set_override(user_id, language_code=normalized)
        return self.get_effective(user_id)

    def reset_language_override(self, user_id: int) -> EffectiveUserPreferences:
        self._set_override(user_id, language_code=None, force_language_null=True)
        return self.get_effective(user_id)

    def _set_override(
        self,
        user_id: int,
        *,
        send_original_caption: bool | None = None,
        send_original_link: bool | None = None,
        prefer_video_note: bool | None = None,
        language_code: str | None = None,
        force_language_null: bool = False,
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
                send_original_link=(
                    send_original_link
                    if send_original_link is not None
                    else current.send_original_link
                ),
                prefer_video_note=(
                    prefer_video_note
                    if prefer_video_note is not None
                    else current.prefer_video_note
                ),
                language_code=(
                    None
                    if force_language_null
                    else (language_code if language_code is not None else current.language_code)
                ),
            )
        )

    @staticmethod
    def _normalize_locale(v: str | None) -> str | None:
        if v is None:
            return None
        s = str(v).strip().lower()
        if not s:
            return None
        s = s.replace("_", "-")
        out = s.split("-", 1)[0]
        return out or None
