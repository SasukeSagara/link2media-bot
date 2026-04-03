"""Регистрируемые хендлеры Telegram-бота (подпакет presentation.telegram.handlers)."""

from __future__ import annotations

from .error_handling import on_application_error
from .settings import cmd_settings, on_settings_callback
from .update_handlers import cmd_help, cmd_start, on_inline_query, on_text

__all__ = [
    "cmd_help",
    "cmd_settings",
    "cmd_start",
    "on_application_error",
    "on_inline_query",
    "on_settings_callback",
    "on_text",
]
