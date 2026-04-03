"""Точка входа: логирование, очередь загрузок, polling."""

from __future__ import annotations

import logging

from pydantic import ValidationError
from telegram import BotCommand, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    InlineQueryHandler,
    MessageHandler,
    filters,
)

from app.application.context import get_current_job_id
from app.config import get_settings
from app.application.user_preferences_service import UserPreferencesService
from app.infrastructure.user_preferences.sqlite_repository import (
    SQLiteUserPreferencesRepository,
)
from app.presentation.telegram.error_handling import on_application_error
from app.presentation.telegram.handlers import (
    cmd_help,
    cmd_settings,
    cmd_start,
    on_inline_query,
    on_settings_callback,
    on_text,
)
from app.presentation.telegram.i18n import available_locales, t
from app.infrastructure.queue.download_queue import DownloadQueue


class _JobIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.job_id = get_current_job_id() or "-"
        return True


def _setup_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - [job:%(job_id)s] - %(message)s",
        level=level,
    )
    job_filter = _JobIdFilter()
    for h in logging.getLogger().handlers:
        h.addFilter(job_filter)


def main() -> None:
    try:
        settings = get_settings()
    except ValidationError as e:
        msgs = "; ".join(
            f"{'/'.join(str(x) for x in err['loc'])}: {err['msg']}"
            for err in e.errors()
        )
        raise SystemExit(f"Ошибка конфигурации: {msgs}") from e

    _setup_logging(settings.log_level)

    async def post_init(app: Application) -> None:
        q = DownloadQueue(
            worker_count=settings.download_workers,
            max_queue_size=settings.max_queue_size,
        )
        await q.start()
        app.bot_data["download_queue"] = q
        prefs_repo = SQLiteUserPreferencesRepository(settings.user_prefs_db_path)
        app.bot_data["user_preferences_service"] = UserPreferencesService(
            prefs_repo,
            settings,
        )
        locales = available_locales()
        commands_default = [
            BotCommand("start", t("en", "command_start_label")),
            BotCommand("help", t("en", "command_help_label")),
            BotCommand("settings", t("en", "command_settings_label")),
        ]
        await app.bot.set_my_commands(commands_default)

        for locale in sorted(locales):
            commands_locale = [
                BotCommand("start", t(locale, "command_start_label")),
                BotCommand("help", t(locale, "command_help_label")),
                BotCommand("settings", t(locale, "command_settings_label")),
            ]
            await app.bot.set_my_commands(commands_locale, language_code=locale)

    async def post_shutdown(app: Application) -> None:
        q = app.bot_data.get("download_queue")
        if isinstance(q, DownloadQueue):
            snap = q.snapshot()
            logging.getLogger(__name__).info("queue snapshot before stop: %s", snap)
            await q.stop(drain_timeout_sec=settings.queue_shutdown_timeout_sec)

    application = (
        Application.builder()
        .token(settings.bot_token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("settings", cmd_settings))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    application.add_handler(CallbackQueryHandler(on_settings_callback, pattern=r"^settings:"))
    application.add_handler(InlineQueryHandler(on_inline_query))
    application.add_error_handler(on_application_error)

    log = logging.getLogger(__name__)
    log.info(
        "Бот запущен (воркеров очереди: %s)",
        settings.download_workers,
    )
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
