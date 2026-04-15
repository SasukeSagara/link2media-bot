"""Пользовательские настройки и effective-представление."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UserPreferences:
    user_id: int
    send_original_caption: bool | None = None
    send_original_link: bool | None = None
    prefer_video_note: bool | None = None
    language_code: str | None = None


@dataclass(frozen=True)
class EffectiveUserPreferences:
    send_original_caption: bool
    send_original_link: bool
    prefer_video_note: bool
    language_code: str
