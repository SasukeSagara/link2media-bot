"""Обработчики Telegram: команды, сообщения, inline."""

from __future__ import annotations

import asyncio
import logging
import uuid
from functools import partial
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
from app.config import get_settings
from app.download_result import DownloadResult
from app.queue import DownloadQueue
from app.sources.registry import resolve_url_from_text
from app.ytdlp_download import MAX_PHOTO_BYTES, MAX_VIDEO_BYTES

logger = logging.getLogger(__name__)

# Telegram: в одном альбоме от 2 до 10 элементов; больше — несколько сообщений
TELEGRAM_ALBUM_MAX = 10

_VIDEO_SUFFIX = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


def _is_video_file(p: Path) -> bool:
    return p.suffix.lower() in _VIDEO_SUFFIX


def _filter_gallery_paths(paths: list[Path]) -> list[Path]:
    good: list[Path] = []
    for p in paths:
        if not p.is_file():
            continue
        sz = p.stat().st_size
        if _is_video_file(p):
            if sz <= MAX_VIDEO_BYTES:
                good.append(p)
        else:
            if sz <= MAX_PHOTO_BYTES:
                good.append(p)
    return good


def _unlink_paths(paths: tuple[Path, ...] | list[Path]) -> None:
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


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

    try:
        result: DownloadResult = await dq.submit(partial(source.download, url, inline=False))
    except Exception:
        logger.exception("очередь: ошибка загрузки")
        await msg.reply_text("Ошибка при загрузке. Попробуйте позже.")
        return

    s = get_settings()
    cap = result.meta.caption if s.send_original_caption else None

    if result.kind == "gallery":
        paths = _filter_gallery_paths(list(result.gallery_paths))
        try:
            if not paths:
                await msg.reply_text(
                    "Альбом слишком тяжёлый для лимитов Telegram или пустой. "
                    "Попробуйте другую ссылку."
                )
                return
            await _send_gallery_to_message(msg, paths, caption=cap)
        finally:
            _unlink_paths(result.gallery_paths)
        return

    path = result.video_path
    if not path:
        await msg.reply_text("Не удалось скачать видео. Проверьте ссылку или попробуйте позже.")
        return
    try:
        size = path.stat().st_size
        if size > MAX_VIDEO_BYTES:
            await msg.reply_text(
                "Файл больше 50 МБ — Telegram не примет такое видео от бота."
            )
            return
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

    async def _job() -> DownloadResult:
        return await dq.submit(partial(source.download, url, inline=True))

    try:
        result = await asyncio.wait_for(_job(), timeout=s.inline_timeout_sec)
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

    if result.kind == "gallery":
        _unlink_paths(result.gallery_paths)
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
        if path.stat().st_size > MAX_VIDEO_BYTES:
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
