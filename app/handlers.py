"""Обработчики Telegram: команды, сообщения, inline."""

from __future__ import annotations

import asyncio
import logging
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
from telegram.ext import ContextTypes

from app.access import deny_inline_answer, deny_message, is_user_allowed
from app.config import get_settings
from app.queue import DownloadQueue
from app.sources.registry import resolve_url_from_text

logger = logging.getLogger(__name__)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id if update.effective_user else None
    if not is_user_allowed(uid):
        await update.effective_message.reply_text("Доступ к боту ограничен.")
        return

    s = get_settings()
    cache_hint = ""
    if s.cache_chat_id is None:
        cache_hint = (
            "\n\nДля стабильного inline задайте TELEGRAM_CACHE_CHAT_ID "
            "(канал/группа, бот — админ), иначе inline использует ваш ЛС "
            "(нужен /start у бота)."
        )
    await update.effective_message.reply_text(
        "Пришлите ссылку на видео — скачаю и отправлю.\n\n"
        "Поддерживаются сайты, которые умеет yt-dlp (TikTok, Instagram*, YouTube Shorts и др.).\n"
        "В любом чате: @%s и вставьте ссылку.\n"
        "Inline грузит файл через Telegram, как в личке.\n\n"
        "*Instagram может требовать cookies — см. документацию yt-dlp."
        % (context.bot.username or "бот",)
        + cache_hint
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg or not msg.text:
        return
    uid = update.effective_user.id if update.effective_user else None
    if not is_user_allowed(uid):
        await deny_message(update)
        return

    resolved = resolve_url_from_text(msg.text)
    if not resolved:
        return
    url, source = resolved

    await msg.chat.send_action(ChatAction.UPLOAD_VIDEO)
    dq: DownloadQueue = context.bot_data["download_queue"]

    try:
        path, meta = await dq.submit(partial(source.download, url, inline=False))
    except Exception:
        logger.exception("очередь: ошибка загрузки")
        await msg.reply_text("Ошибка при загрузке. Попробуйте позже.")
        return

    if not path:
        await msg.reply_text("Не удалось скачать видео. Проверьте ссылку или попробуйте позже.")
        return
    s = get_settings()
    try:
        size = path.stat().st_size
        if size > 50 * 1024 * 1024:
            await msg.reply_text(
                "Файл больше 50 МБ — Telegram не примет такое видео от бота."
            )
            return
        cap = meta.caption if s.send_original_caption else None
        with path.open("rb") as f:
            await msg.reply_video(
                video=f,
                supports_streaming=True,
                caption=cap,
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
    uid = q.from_user.id if q.from_user else None
    if not is_user_allowed(uid):
        await deny_inline_answer(q)
        return

    s = get_settings()
    query = (q.query or "").strip()
    resolved = resolve_url_from_text(query)
    if not resolved:
        await q.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid.uuid4()),
                    title="Вставьте ссылку на видео",
                    description="TikTok, Instagram, YouTube…",
                    input_message_content=InputTextMessageContent(
                        message_text="Нужна ссылка на видео (см. поддерживаемые сайты yt-dlp)."
                    ),
                )
            ],
            cache_time=10,
            is_personal=True,
        )
        return

    url, source = resolved
    dq: DownloadQueue = context.bot_data["download_queue"]

    async def _job():
        return await dq.submit(partial(source.download, url, inline=True))

    try:
        path, meta = await asyncio.wait_for(_job(), timeout=s.inline_timeout_sec)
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

    cache_id = s.cache_chat_id
    user_id = q.from_user.id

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

        cap = meta.caption if s.send_original_caption else None
        await q.answer(
            [
                InlineQueryResultCachedVideo(
                    id=str(uuid.uuid4())[:64],
                    video_file_id=file_id,
                    title=(meta.title or "Видео")[:120],
                    description=meta.description,
                    caption=cap,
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
