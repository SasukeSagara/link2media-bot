"""Telegram delivery-слой: отправка медиа и inline-ответов."""

from __future__ import annotations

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
)
from telegram.error import Forbidden, TelegramError

from app.config import get_settings

logger = logging.getLogger(__name__)
_VIDEO_SUFFIX = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


def _is_video_file(path: Path) -> bool:
    return path.suffix.lower() in _VIDEO_SUFFIX


async def send_gallery_to_message(
    msg, paths: list[Path], *, caption: str | None
) -> None:
    if not paths:
        await msg.reply_text(
            "Не удалось подготовить файлы для Telegram (размер или формат)."
        )
        return

    caption_used = False

    def _take_caption() -> str | None:
        nonlocal caption_used
        if not caption or caption_used:
            return None
        caption_used = True
        return caption

    album_max = get_settings().telegram_album_max
    for i in range(0, len(paths), album_max):
        chunk = paths[i : i + album_max]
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


async def answer_inline_timeout(query, url: str) -> None:
    await query.answer(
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


async def answer_inline_gallery_hint(query, url: str, count: int) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=f"Альбом ({count} файлов)",
                description="Откройте бота в личку — в inline альбомы не отправляются",
                input_message_content=InputTextMessageContent(message_text=url),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_unavailable(query, url: str) -> None:
    await query.answer(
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


async def answer_inline_video_too_large(query, url: str) -> None:
    await query.answer(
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


async def answer_inline_download_failed(query, url: str) -> None:
    await query.answer(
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


async def answer_inline_empty_query(query) -> None:
    await query.answer(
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


async def answer_inline_cached_video(
    query, file_id: str, title: str, description: str | None, caption: str | None
) -> None:
    await query.answer(
        [
            InlineQueryResultCachedVideo(
                id=str(uuid.uuid4())[:64],
                video_file_id=file_id,
                title=title[:120],
                description=description,
                caption=caption,
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def upload_video_to_cache_or_user(
    bot, path: Path, *, cache_chat_id: int | None, user_id: int
) -> str | None:
    file_id: str | None = None
    msg_id: int | None = None
    used_chat: int | None = None

    if cache_chat_id is not None:
        try:
            with path.open("rb") as f:
                m = await bot.send_video(
                    chat_id=cache_chat_id, video=f, supports_streaming=True
                )
            if m and m.video:
                file_id = m.video.file_id
                msg_id = m.message_id
                used_chat = cache_chat_id
        except TelegramError:
            logger.exception("send_video в TELEGRAM_CACHE_CHAT_ID")

    if file_id is None:
        try:
            with path.open("rb") as f:
                m = await bot.send_video(
                    chat_id=user_id, video=f, supports_streaming=True
                )
            if m and m.video:
                file_id = m.video.file_id
                msg_id = m.message_id
                used_chat = user_id
        except Forbidden:
            pass
        except TelegramError:
            logger.exception("send_video в ЛС пользователю")

    if msg_id is not None and used_chat is not None:
        try:
            await bot.delete_message(chat_id=used_chat, message_id=msg_id)
        except TelegramError:
            pass
    return file_id


async def upload_video_note_to_cache_or_user(
    bot, path: Path, *, cache_chat_id: int | None, user_id: int
) -> str | None:
    file_id: str | None = None
    msg_id: int | None = None
    used_chat: int | None = None

    if cache_chat_id is not None:
        try:
            with path.open("rb") as f:
                m = await bot.send_video_note(chat_id=cache_chat_id, video_note=f)
            if m and m.video_note:
                file_id = m.video_note.file_id
                msg_id = m.message_id
                used_chat = cache_chat_id
        except TelegramError:
            logger.exception("send_video_note в TELEGRAM_CACHE_CHAT_ID")

    if file_id is None:
        try:
            with path.open("rb") as f:
                m = await bot.send_video_note(chat_id=user_id, video_note=f)
            if m and m.video_note:
                file_id = m.video_note.file_id
                msg_id = m.message_id
                used_chat = user_id
        except Forbidden:
            pass
        except TelegramError:
            logger.exception("send_video_note в ЛС пользователю")

    if msg_id is not None and used_chat is not None:
        try:
            await bot.delete_message(chat_id=used_chat, message_id=msg_id)
        except TelegramError:
            pass
    return file_id
