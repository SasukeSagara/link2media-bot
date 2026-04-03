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
from app.presentation.telegram.handlers import (
    cmd_help,
    cmd_settings,
    cmd_start,
    on_application_error,
    on_inline_query,
    on_settings_callback,
    on_text,
)
from app.presentation.i18n import available_locales, t
from app.infrastructure.media_cache import SqliteMediaFileCacheRepository
from app.infrastructure.queue import DownloadQueue
from app.infrastructure.observability.metrics_admin import (
    MetricsAdminServer,
    MetricsRuntimeState,
)
from app.infrastructure.rate_limit import SlidingWindowRateLimiter


class _JobIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.job_id = get_current_job_id() or "-"
        return True


class _DemoteTelegramBotApiHttpxFilter(logging.Filter):
    """INFO httpx об успешных вызовах Bot API (polling, send*, deleteMessage, …) → DEBUG."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != "httpx" or record.levelno != logging.INFO:
            return True
        msg = record.getMessage()
        if "api.telegram.org" in msg and " 200 " in msg:
            record.levelno = logging.DEBUG
            record.levelname = logging.getLevelName(logging.DEBUG)
        return True


def _setup_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - [job:%(job_id)s] - %(message)s",
        level=level,
    )
    job_filter = _JobIdFilter()
    tg_api_filter = _DemoteTelegramBotApiHttpxFilter()
    for h in logging.getLogger().handlers:
        h.addFilter(job_filter)
        h.addFilter(tg_api_filter)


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

    metrics_runtime = MetricsRuntimeState()
    metrics_server: MetricsAdminServer | None = None
    if settings.metrics_http_port is not None:
        metrics_server = MetricsAdminServer(
            bind_host=settings.metrics_http_bind,
            port=settings.metrics_http_port,
            runtime=metrics_runtime,
        )
        metrics_server.start()

    async def post_init(app: Application) -> None:
        q = DownloadQueue(
            worker_count=settings.download_workers,
            max_queue_size=settings.max_queue_size,
            max_pending_per_user=settings.max_pending_per_user,
        )
        await q.start()
        app.bot_data["download_queue"] = q
        metrics_runtime.queue = q
        if settings.rate_limit_max_per_minute > 0:
            app.bot_data["rate_limiter"] = SlidingWindowRateLimiter(
                max_requests=settings.rate_limit_max_per_minute,
                window_sec=60.0,
            )
        else:
            app.bot_data["rate_limiter"] = None
        if settings.media_cache_db_path:
            app.bot_data["media_cache_repository"] = SqliteMediaFileCacheRepository(
                settings.media_cache_db_path
            )
        else:
            app.bot_data["media_cache_repository"] = None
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
        metrics_runtime.queue = None
        q = app.bot_data.get("download_queue")
        if isinstance(q, DownloadQueue):
            snap = q.snapshot()
            logging.getLogger(__name__).info("queue snapshot before stop: %s", snap)
            await q.stop(drain_timeout_sec=settings.queue_shutdown_timeout_sec)
        if metrics_server is not None:
            metrics_server.shutdown()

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
    if settings.use_webhook:
        if not settings.webhook_url:
            raise SystemExit("USE_WEBHOOK=true требует WEBHOOK_URL")
        path = settings.webhook_path
        if not path.startswith("/"):
            path = "/" + path
        application.run_webhook(
            listen=settings.webhook_listen,
            port=settings.webhook_port,
            url_path=path.lstrip("/"),
            webhook_url=f"{settings.webhook_url.rstrip('/')}{path}",
            allowed_updates=Update.ALL_TYPES,
            secret_token=settings.webhook_secret_token,
        )
    else:
        application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
