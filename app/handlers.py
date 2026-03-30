"""Обработчики Telegram: команды, сообщения, inline."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path
from typing import Any

from telegram import (
    InlineQueryResultArticle,
    InlineQueryResultCachedVideo,
    InputMediaPhoto,
    InputMediaVideo,
    InputTextMessageContent,
    Update,
)
from telegram.constants import ChatAction
from telegram.error import Forbidden, TelegramError
from telegram.ext import ContextTypes

from app.access import deny_inline_answer, deny_message, is_user_allowed
from app.application.download_service import DownloadService
from app.application.errors import (
    DownloadTimeoutError,
    FileTooLargeError,
    map_download_error_to_message,
)
from app.config import get_settings
from app.queue import DownloadQueue
from app.sources.registry import resolve_url_from_text
from app.ytdlp_download import MAX_PHOTO_BYTES, MAX_VIDEO_BYTES

logger = logging.getLogger(__name__)

# Telegram: в одном альбоме от 2 до 10 элементов; больше — несколько сообщений
TELEGRAM_ALBUM_MAX = 10

_VIDEO_SUFFIX = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


def _is_video_file(p: Path) -> bool:
    return p.suffix.lower() in _VIDEO_SUFFIX


async def _send_gallery_to_message(
    msg,
    paths: list[Path],
    *,
    caption: str | None,
) -> None:
    if not paths:
        await msg.reply_text("Не удалось подготовить файлы для Telegram (размер или формат).")
        return

    caption_used = False

    def _take_caption() -> str | None:
        nonlocal caption_used
        if not caption or caption_used:
            return None
        caption_used = True
        return caption

    for i in range(0, len(paths), TELEGRAM_ALBUM_MAX):
        chunk = paths[i:i + TELEGRAM_ALBUM_MAX]
        if len(chunk) == 1:
            p = chunk[0]
            cap = _take_caption()
            if _is_video_file(p):
                with p.open("rb") as f:
                    await msg.reply_video(video=f, caption=cap, supports_streaming=True)
            else:
                with p.open("rb") as f:
                    await msg.reply_photo(photo=f, caption=cap)
            continue

        media: list[Any] = []
        files_to_close: list[Any] = []
        try:
            for j, p in enumerate(chunk):
                cap_j = _take_caption() if j == 0 else None
                fh = p.open("rb")
                files_to_close.append(fh)
                if _is_video_file(p):
                    media.append(InputMediaVideo(media=fh, caption=cap_j))
                else:
                    media.append(InputMediaPhoto(media=fh, caption=cap_j))
            await msg.reply_media_group(media=media)
        finally:
            for fh in files_to_close:
                try:
                    fh.close()
                except OSError:
                    pass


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
        "Пришлите ссылку — скачаю видео или альбом (фото/карусель), если yt-dlp это отдаёт.\n\n"
        "Поддерживаются сайты из yt-dlp (TikTok, Instagram*, YouTube Shorts и др.).\n"
        "В любом чате: @%s и вставьте ссылку.\n"
        "Альбомы в inline лучше открывать бота в личку.\n\n"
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

    await msg.chat.send_action(ChatAction.UPLOAD_DOCUMENT)
    dq: DownloadQueue = context.bot_data["download_queue"]
    service = DownloadService(dq)

    try:
        result = await service.download(source, url, inline=False)
    except Exception as e:
        await msg.reply_text(map_download_error_to_message(e))
        return

    s = get_settings()
    prepared = service.prepare_message_result(
        result,
        send_original_caption=s.send_original_caption,
    )

    if prepared.kind == "gallery":
        try:
            if not prepared.gallery_paths:
                await msg.reply_text(
                    "Альбом слишком тяжёлый для лимитов Telegram или пустой. "
                    "Попробуйте другую ссылку."
                )
                return
            await _send_gallery_to_message(
                msg,
                list(prepared.gallery_paths),
                caption=prepared.caption,
            )
        finally:
            service.cleanup_result(result)
        return

    path = prepared.video_path
    if not path:
        await msg.reply_text("Не удалось скачать видео. Проверьте ссылку или попробуйте позже.")
        return
    try:
        service.validate_video_size(path)
        with path.open("rb") as f:
            await msg.reply_video(
                video=f,
                supports_streaming=True,
                caption=prepared.caption,
            )
    except FileTooLargeError:
        await msg.reply_text("Файл больше 50 МБ — Telegram не примет такое видео от бота.")
    finally:
        service.cleanup_result(result)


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
    service = DownloadService(dq)

    try:
        result = await service.download_with_timeout(
            source,
            url,
            inline=True,
            timeout_sec=s.inline_timeout_sec,
        )
    except DownloadTimeoutError:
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

    if result.kind == "gallery":
        service.cleanup_result(result)
        n = len(result.gallery_paths)
        await q.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid.uuid4()),
                    title=f"Альбом ({n} файлов)",
                    description="Откройте бота в личку — в inline альбомы не отправляются",
                    input_message_content=InputTextMessageContent(message_text=url),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return

    path = result.video_path
    meta = result.meta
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
        try:
            service.validate_video_size(path)
        except FileTooLargeError:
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
        service.cleanup_result(result)
