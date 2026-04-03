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
    Message,
    MessageEntity,
)
from telegram.error import Forbidden, TelegramError

from app.config import get_settings
from app.presentation.i18n import (
    inline_gallery_hint_description,
    inline_gallery_hint_title,
    t,
)

logger = logging.getLogger(__name__)
_VIDEO_SUFFIX = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


def _is_video_file(path: Path) -> bool:
    return path.suffix.lower() in _VIDEO_SUFFIX


async def send_gallery_to_message(
    msg,
    paths: list[Path],
    *,
    caption: str | None,
    caption_entities: tuple[MessageEntity, ...] = (),
    locale: str,
    standalone: bool = False,
) -> Message | None:
    """Отправляет альбом/одно фото; возвращает первое сообщение с контентом (для reply с полным текстом).

    Если standalone=True — без reply на сообщение пользователя (чтобы цепочка была «медиа → текст», а не «ссылка → медиа → текст»).
    """
    if not paths:
        await msg.reply_text(t(locale, "delivery_gallery_prepare_failed"))
        return None

    caption_used = False
    caption_entities_used = False
    first_sent: Message | None = None

    def _take_caption() -> str | None:
        nonlocal caption_used
        if not caption or caption_used:
            return None
        caption_used = True
        return caption

    def _take_caption_entities() -> tuple[MessageEntity, ...]:
        nonlocal caption_entities_used
        if not caption_entities or caption_entities_used:
            return ()
        caption_entities_used = True
        return caption_entities

    bot = msg.get_bot()
    chat_id = msg.chat_id
    message_thread_id = msg.message_thread_id

    album_max = get_settings().telegram_album_max
    for i in range(0, len(paths), album_max):
        chunk = paths[i : i + album_max]
        if len(chunk) == 1:
            p = chunk[0]
            cap = _take_caption()
            cap_ent = _take_caption_entities()
            if standalone:
                if _is_video_file(p):
                    with p.open("rb") as f:
                        m = await bot.send_video(
                            chat_id=chat_id,
                            message_thread_id=message_thread_id,
                            video=f,
                            caption=cap,
                            caption_entities=cap_ent or None,
                            supports_streaming=True,
                        )
                else:
                    with p.open("rb") as f:
                        m = await bot.send_photo(
                            chat_id=chat_id,
                            message_thread_id=message_thread_id,
                            photo=f,
                            caption=cap,
                            caption_entities=cap_ent or None,
                        )
            elif _is_video_file(p):
                with p.open("rb") as f:
                    m = await msg.reply_video(
                        video=f,
                        caption=cap,
                        caption_entities=cap_ent,
                        supports_streaming=True,
                    )
            else:
                with p.open("rb") as f:
                    m = await msg.reply_photo(
                        photo=f,
                        caption=cap,
                        caption_entities=cap_ent,
                    )
            if first_sent is None:
                first_sent = m
            continue

        media: list[Any] = []
        files_to_close: list[Any] = []
        try:
            for j, p in enumerate(chunk):
                cap_j = _take_caption() if j == 0 else None
                cap_entities_j = _take_caption_entities() if j == 0 else ()
                fh = p.open("rb")
                files_to_close.append(fh)
                if _is_video_file(p):
                    media.append(
                        InputMediaVideo(
                            media=fh,
                            caption=cap_j,
                            caption_entities=cap_entities_j,
                        )
                    )
                else:
                    media.append(
                        InputMediaPhoto(
                            media=fh,
                            caption=cap_j,
                            caption_entities=cap_entities_j,
                        )
                    )
            if standalone:
                messages = await bot.send_media_group(
                    chat_id=chat_id,
                    media=media,
                    message_thread_id=message_thread_id,
                )
            else:
                messages = await msg.reply_media_group(media=media)
            if first_sent is None and messages:
                first_sent = messages[0]
        finally:
            for fh in files_to_close:
                try:
                    fh.close()
                except OSError:
                    pass
    return first_sent


async def answer_inline_timeout(query, url: str, *, locale: str) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=t(locale, "inline_timeout_title"),
                description=t(locale, "inline_timeout_desc"),
                input_message_content=InputTextMessageContent(message_text=url),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_gallery_hint(query, url: str, count: int, *, locale: str) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=inline_gallery_hint_title(locale, count),
                description=inline_gallery_hint_description(locale, count),
                input_message_content=InputTextMessageContent(message_text=url),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_unavailable(query, url: str, *, locale: str) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=t(locale, "inline_unavailable_title"),
                description=t(locale, "inline_unavailable_desc"),
                input_message_content=InputTextMessageContent(message_text=url),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_video_too_large(query, url: str, *, locale: str) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=t(locale, "inline_too_large_title"),
                description=t(locale, "inline_too_large_desc"),
                input_message_content=InputTextMessageContent(message_text=url),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_download_failed(query, url: str, *, locale: str) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=t(locale, "inline_download_failed_title"),
                description=t(locale, "inline_download_failed_desc"),
                input_message_content=InputTextMessageContent(message_text=url),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_user_error_message(
    query,
    *,
    error_message: str,
    locale: str,
) -> None:
    """Сообщение об ошибке скачивания в inline (текст из map_download_error_to_message)."""
    desc = error_message if len(error_message) <= 120 else f"{error_message[:117]}..."
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=t(locale, "err_inline_article_title"),
                description=desc,
                input_message_content=InputTextMessageContent(message_text=error_message),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_empty_query(query, *, locale: str) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=t(locale, "inline_empty_query_title"),
                description=t(locale, "inline_empty_query_desc"),
                input_message_content=InputTextMessageContent(
                    message_text=t(locale, "inline_empty_query_text")
                ),
            )
        ],
        cache_time=10,
        is_personal=True,
    )


async def answer_inline_cached_video(
    query,
    file_id: str,
    title: str,
    description: str | None,
    caption: str | None,
    caption_entities: tuple[MessageEntity, ...] = (),
    *,
    locale: str,
) -> None:
    await query.answer(
        [
            InlineQueryResultCachedVideo(
                id=str(uuid.uuid4())[:64],
                video_file_id=file_id,
                title=title[:120],
                description=description,
                caption=caption,
                caption_entities=caption_entities,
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


async def try_deliver_cached_video_chat(
    msg: Message,
    file_id: str,
    *,
    caption: str | None,
    caption_entities: tuple[MessageEntity, ...],
    standalone: bool,
) -> Message | None:
    """Одно видео по file_id из кэша; при ошибке Telegram — None."""
    try:
        bot = msg.get_bot()
        if standalone:
            return await bot.send_video(
                chat_id=msg.chat_id,
                message_thread_id=msg.message_thread_id,
                video=file_id,
                supports_streaming=True,
                caption=None,
            )
        return await msg.reply_video(
            video=file_id,
            supports_streaming=True,
            caption=caption,
            caption_entities=caption_entities,
        )
    except TelegramError:
        return None
