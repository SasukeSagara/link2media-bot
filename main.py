"""Точка входа: логирование, очередь загрузок, polling."""

from __future__ import annotations

import logging

from pydantic import ValidationError
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    InlineQueryHandler,
    MessageHandler,
    filters,
)

from app.config import get_settings
from app.handlers import cmd_help, cmd_start, on_inline_query, on_text
from app.queue import DownloadQueue


def _setup_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=level,
    )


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

    async def post_shutdown(app: Application) -> None:
        q = app.bot_data.get("download_queue")
        if isinstance(q, DownloadQueue):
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
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    application.add_handler(InlineQueryHandler(on_inline_query))

    log = logging.getLogger(__name__)
    log.info(
        "Бот запущен (воркеров очереди: %s)",
        settings.download_workers,
    )
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
