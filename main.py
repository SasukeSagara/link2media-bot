"""
Telegram-бот: загрузка TikTok по ссылке + inline-режим.
Настройки через переменные окружения:
  BOT_TOKEN (обяз.)
  LOG_LEVEL (необяз.)
  TELEGRAM_CACHE_CHAT_ID (необяз., рекомендуется для стабильного inline)
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import uuid
from functools import partial

from telegram import (
    InlineQueryResultArticle,
    InlineQueryResultCachedVideo,
    InputTextMessageContent,
    Update,
)
from telegram.constants import ChatAction
from telegram.error import Forbidden, TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    InlineQueryHandler,
    MessageHandler,
    filters,
)

from tiktok import download_to_file


def _configure_logging() -> None:
    level_name = os.environ.get("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=level,
    )


_configure_logging()
logger = logging.getLogger(__name__)

# Ответ на inline-запрос должен уложиться примерно в 10 с (ограничение Telegram)
INLINE_TOTAL_TIMEOUT = float(os.environ.get("INLINE_TIMEOUT_SEC", "9"))

TIKTOK_RE = re.compile(
    r"(https?://(?:www\.|vm\.|vt\.|m\.)?(?:tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com)/[^\s]+)",
    re.IGNORECASE,
)


def _cache_chat_id() -> int | None:
    raw = os.environ.get("TELEGRAM_CACHE_CHAT_ID", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        logger.warning("TELEGRAM_CACHE_CHAT_ID не число, игнорируем")
        return None


def find_tiktok_url(text: str) -> str | None:
    m = TIKTOK_RE.search(text or "")
    return m.group(1).rstrip(").,]") if m else None


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cache_hint = ""
    if not _cache_chat_id():
        cache_hint = (
            "\n\nДля стабильного inline укажите TELEGRAM_CACHE_CHAT_ID "
            "(канал/группа, бот — админ): иначе inline использует ваш ЛС "
            "(нужен /start у бота)."
        )
    await update.effective_message.reply_text(
        "Пришлите ссылку на видео TikTok — скачаю и отправлю.\n\n"
        "В любом чате можно набрать @%s и вставить ссылку.\n"
        "Inline работает через загрузку видео на серверы Telegram (как в ЛС), "
        "а не по прямой ссылке TikTok."
        % (context.bot.username or "имя_бота",)
        + cache_hint
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg or not msg.text:
        return
    url = find_tiktok_url(msg.text)
    if not url:
        return
    await msg.chat.send_action(ChatAction.UPLOAD_VIDEO)
    loop = asyncio.get_event_loop()
    path, meta = await loop.run_in_executor(None, partial(download_to_file, url))
    if not path:
        await msg.reply_text("Не удалось скачать видео. Проверьте ссылку или попробуйте позже.")
        return
    try:
        size = path.stat().st_size
        if size > 50 * 1024 * 1024:
            await msg.reply_text(
                "Файл больше 50 МБ — Telegram не примет такое видео от бота."
            )
            return
        with path.open("rb") as f:
            await msg.reply_video(
                video=f,
                supports_streaming=True,
                caption=meta.caption,
            )
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


async def on_inline_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.inline_query
    if not q:
        return
    query = (q.query or "").strip()
    url = find_tiktok_url(query)
    if not url:
        await q.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid.uuid4()),
                    title="Вставьте ссылку на TikTok",
                    description="Например: https://www.tiktok.com/@user/video/123",
                    input_message_content=InputTextMessageContent(
                        message_text="Нужна ссылка на видео TikTok."
                    ),
                )
            ],
            cache_time=10,
            is_personal=True,
        )
        return

    loop = asyncio.get_event_loop()
    cache_id = _cache_chat_id()
    user_id = q.from_user.id

    async def _run() -> tuple:
        return await loop.run_in_executor(
            None, partial(download_to_file, url, inline=True)
        )

    try:
        path, meta = await asyncio.wait_for(_run(), timeout=INLINE_TOTAL_TIMEOUT)
    except asyncio.TimeoutError:
        await q.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid.uuid4()),
                    title="Не успели за отведённое время",
                    description="Откройте бота и пришлите ссылку в личку",
                    input_message_content=InputTextMessageContent(message_text=url),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    if not path:
        await q.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid.uuid4()),
                    title="Не удалось скачать видео",
                    description="Попробуйте ссылку в личку боту",
                    input_message_content=InputTextMessageContent(message_text=url),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    try:
        if path.stat().st_size > 50 * 1024 * 1024:
            await q.answer(
                [
                    InlineQueryResultArticle(
                        id=str(uuid.uuid4()),
                        title="Видео больше 50 МБ",
                        description="Telegram не примет такой файл",
                        input_message_content=InputTextMessageContent(message_text=url),
                    )
                ],
                cache_time=0,
                is_personal=True,
            )
            return

        file_id: str | None = None
        msg_id: int | None = None
        used_chat: int | None = None

        if cache_id is not None:
            try:
                with path.open("rb") as f:
                    m = await context.bot.send_video(
                        chat_id=cache_id,
                        video=f,
                        supports_streaming=True,
                    )
                if m and m.video:
                    file_id = m.video.file_id
                    msg_id = m.message_id
                    used_chat = cache_id
            except TelegramError:
                logger.exception("send_video в TELEGRAM_CACHE_CHAT_ID")

        if file_id is None:
            try:
                with path.open("rb") as f:
                    m = await context.bot.send_video(
                        chat_id=user_id,
                        video=f,
                        supports_streaming=True,
                    )
                if m and m.video:
                    file_id = m.video.file_id
                    msg_id = m.message_id
                    used_chat = user_id
            except Forbidden:
                pass
            except TelegramError:
                logger.exception("send_video в ЛС пользователю")

        if file_id is None:
            await q.answer(
                [
                    InlineQueryResultArticle(
                        id=str(uuid.uuid4()),
                        title="Inline недоступен",
                        description="Нажмите /start в боте или задайте TELEGRAM_CACHE_CHAT_ID",
                        input_message_content=InputTextMessageContent(message_text=url),
                    )
                ],
                cache_time=0,
                is_personal=True,
            )
            return

        if msg_id is not None and used_chat is not None:
            try:
                await context.bot.delete_message(chat_id=used_chat, message_id=msg_id)
            except TelegramError:
                pass

        await q.answer(
            [
                InlineQueryResultCachedVideo(
                    id=str(uuid.uuid4())[:64],
                    video_file_id=file_id,
                    title=(meta.title or "TikTok")[:120],
                    description=(meta.description or None),
                )
            ],
            cache_time=60,
            is_personal=True,
        )
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def main() -> None:
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Задайте переменную окружения BOT_TOKEN")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(InlineQueryHandler(on_inline_query))

    logger.info("Бот запущен")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
