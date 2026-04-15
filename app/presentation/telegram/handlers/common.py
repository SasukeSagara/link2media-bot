"""Shared helpers for handlers: prefs and locale."""

from __future__ import annotations

from telegram.ext import ContextTypes

from app.application.user_preferences_service import UserPreferencesService
from app.config import get_settings
from app.presentation.i18n import normalize_locale_code


def prefs_service(context: ContextTypes.DEFAULT_TYPE) -> UserPreferencesService:
    svc = context.bot_data.get("user_preferences_service")
    if not isinstance(svc, UserPreferencesService):
        raise RuntimeError("UserPreferencesService is not initialized")
    return svc


def resolve_locale(
    context: ContextTypes.DEFAULT_TYPE,
    *,
    user_id: int,
    telegram_language_code: str | None,
) -> str:
    return prefs_service(context).resolve_locale(user_id, telegram_language_code)


def resolve_default_locale() -> str:
    settings = get_settings()
    default_locale = normalize_locale_code(settings.default_locale) or "en"
    if default_locale in settings.supported_locales:
        return default_locale
    if settings.supported_locales:
        return sorted(settings.supported_locales)[0]
    return "en"


def resolve_alternate_locale(
    *,
    current_locale: str,
    telegram_language_code: str | None,
) -> str | None:
    settings = get_settings()
    region_locale = normalize_locale_code(telegram_language_code)
    if region_locale and region_locale in settings.supported_locales and region_locale != current_locale:
        return region_locale
    default_locale = resolve_default_locale()
    if default_locale != current_locale:
        return default_locale
    return None
