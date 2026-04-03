"""Telegram delivery-слой: отправка медиа и inline-ответов."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any, NamedTuple

from telegram import (
    InlineQueryResultArticle,
    InlineQueryResultCachedPhoto,
    InlineQueryResultCachedVideo,
    InputMediaPhoto,
    InputMediaVideo,
    InputTextMessageContent,
    Message,
    MessageEntity,
)
from telegram.error import BadRequest, Forbidden, TelegramError

from app.config import get_settings
from app.infrastructure.media_cache.resolve import MEDIA_CACHE_PROFILE_GALLERY
from app.presentation.i18n import (
    inline_gallery_hint_description,
    inline_gallery_hint_title,
    t,
)

logger = logging.getLogger(__name__)
_VIDEO_SUFFIX = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}
# Bot API: InlineQueryResult*.description до 512 символов.
_INLINE_DESC_MAX_LEN = 512


def _inline_description_for_api(text: str | None) -> str | None:
    if not text:
        return None
    s = text.strip()
    if len(s) <= _INLINE_DESC_MAX_LEN:
        return s
    return s[: _INLINE_DESC_MAX_LEN - 1].rstrip() + "…"


async def answer_inline_query_safe(query, results, **kwargs) -> bool:
    """answerInlineQuery; при истёкшем query id не роняем обработчик update."""
    try:
        await query.answer(results, **kwargs)
        return True
    except BadRequest as e:
        low = str(e).lower()
        if (
            "query is too old" in low
            or "query_id_invalid" in low
            or "response timeout expired" in low
        ):
            logger.warning("inline_query: ответ отклонён (истёк срок или неверный id): %s", e)
            return False
        raise


class GallerySendResult(NamedTuple):
    """Первая «якорная» доставка + все file_id в порядке слайдов (для кеша)."""

    first_message: Message | None
    file_ids: tuple[str, ...]


def gallery_paths_cacheable_as_photos(paths: list[Path]) -> bool:
    """Кеш альбома только из фото: у video file_id другой тип в InputMedia."""
    return bool(paths) and not any(_is_video_file(p) for p in paths)


def _message_primary_file_id(message: Message) -> str | None:
    if message.photo:
        return message.photo[-1].file_id
    if message.video:
        return message.video.file_id
    return None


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
) -> GallerySendResult | None:
    """Отправляет альбом/одно фото; возвращает первое сообщение и file_id слайдов (для кеша).

    Если standalone=True — без reply на сообщение пользователя (чтобы цепочка была «медиа → текст», а не «ссылка → медиа → текст»).
    """
    if not paths:
        await msg.reply_text(t(locale, "delivery_gallery_prepare_failed"))
        return None

    caption_used = False
    caption_entities_used = False
    first_sent: Message | None = None
    collected_ids: list[str] = []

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
            fid = _message_primary_file_id(m)
            if fid:
                collected_ids.append(fid)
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
            for gm in messages or []:
                gf = _message_primary_file_id(gm)
                if gf:
                    collected_ids.append(gf)
        finally:
            for fh in files_to_close:
                try:
                    fh.close()
                except OSError:
                    pass
    return GallerySendResult(first_sent, tuple(collected_ids))


async def answer_inline_timeout(query, url: str, *, locale: str) -> None:
    await answer_inline_query_safe(
        query,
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
    await answer_inline_query_safe(
        query,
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
    await answer_inline_query_safe(
        query,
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
    await answer_inline_query_safe(
        query,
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
    await answer_inline_query_safe(
        query,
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
    await answer_inline_query_safe(
        query,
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
    await answer_inline_query_safe(
        query,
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
    await answer_inline_query_safe(
        query,
        [
            InlineQueryResultCachedVideo(
                id=str(uuid.uuid4())[:64],
                video_file_id=file_id,
                title=title[:120],
                description=_inline_description_for_api(description),
                caption=caption,
                caption_entities=caption_entities,
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def answer_inline_cached_gallery(
    query,
    file_ids: list[str],
    *,
    url: str,
    title: str,
    description: str | None,
    caption: str | None,
    caption_entities: tuple[MessageEntity, ...] = (),
    locale: str,
) -> None:
    """Карусель: статья «как получить весь альбом» + по CachedPhoto на слайд.

    Bot API не даёт одному inline-результату отправить медиагруппу — только один файл
    за выбор. Отдельные фото остаются, чтобы можно было вставить один кадр.
    """
    if not file_ids:
        await answer_inline_download_failed(query, url, locale=locale)
        return
    results: list[Any] = []
    n = len(file_ids)
    if n >= 2:
        bot_username = (query.get_bot().username or "bot").lstrip("@")
        article_id = str(uuid.uuid4())[:64]
        results.append(
            InlineQueryResultArticle(
                id=article_id,
                title=t(locale, "inline_gallery_whole_album_title", count=n)[:64],
                description=t(locale, "inline_gallery_whole_album_subtitle")[:120],
                input_message_content=InputTextMessageContent(
                    message_text=t(
                        locale,
                        "inline_gallery_whole_album_message",
                        count=n,
                        bot=bot_username,
                        url=url,
                    ),
                    disable_web_page_preview=True,
                ),
            )
        )
    desc0 = _inline_description_for_api(description) if description else None
    for idx, fid in enumerate(file_ids):
        tid = str(uuid.uuid4())[:64]
        results.append(
            InlineQueryResultCachedPhoto(
                id=tid,
                photo_file_id=fid,
                title=(title[:120] if idx == 0 else f"{title[:80]} ({idx + 1})"),
                description=desc0 if idx == 0 else None,
                caption=caption if idx == 0 else None,
                caption_entities=caption_entities if idx == 0 else (),
            )
        )
    await answer_inline_query_safe(query, results, cache_time=0, is_personal=True)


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


async def upload_photo_to_cache_or_user(
    bot, path: Path, *, cache_chat_id: int | None, user_id: int
) -> str | None:
    """Один раз отправить фото в cache-chat или ЛС, удалить сообщение, вернуть file_id."""
    file_id: str | None = None
    msg_id: int | None = None
    used_chat: int | None = None

    if cache_chat_id is not None:
        try:
            with path.open("rb") as f:
                m = await bot.send_photo(chat_id=cache_chat_id, photo=f)
            if m and m.photo:
                file_id = m.photo[-1].file_id
                msg_id = m.message_id
                used_chat = cache_chat_id
        except TelegramError:
            logger.exception("send_photo в TELEGRAM_CACHE_CHAT_ID")

    if file_id is None:
        try:
            with path.open("rb") as f:
                m = await bot.send_photo(chat_id=user_id, photo=f)
            if m and m.photo:
                file_id = m.photo[-1].file_id
                msg_id = m.message_id
                used_chat = user_id
        except Forbidden:
            pass
        except TelegramError:
            logger.exception("send_photo в ЛС пользователю")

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


async def try_deliver_cached_video_note_chat(
    msg: Message,
    file_id: str,
    *,
    standalone: bool,
) -> Message | None:
    """Кружок по file_id из кеша."""
    try:
        bot = msg.get_bot()
        if standalone:
            return await bot.send_video_note(
                chat_id=msg.chat_id,
                message_thread_id=msg.message_thread_id,
                video_note=file_id,
            )
        return await msg.reply_video_note(video_note=file_id)
    except TelegramError:
        return None


async def try_deliver_cached_gallery_chat(
    msg: Message,
    file_ids: list[str],
    *,
    caption: str | None,
    caption_entities: tuple[MessageEntity, ...],
    standalone: bool,
) -> Message | None:
    """Медиагруппа по сохранённым file_id (фото); при ошибке Telegram — None."""
    if not file_ids:
        return None
    try:
        bot = msg.get_bot()
        chat_id = msg.chat_id
        message_thread_id = msg.message_thread_id
        album_max = get_settings().telegram_album_max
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

        for i in range(0, len(file_ids), album_max):
            chunk = file_ids[i : i + album_max]
            if len(chunk) == 1:
                fid = chunk[0]
                cap = _take_caption()
                cap_ent = _take_caption_entities()
                if standalone:
                    m = await bot.send_photo(
                        chat_id=chat_id,
                        message_thread_id=message_thread_id,
                        photo=fid,
                        caption=cap,
                        caption_entities=cap_ent or None,
                    )
                else:
                    m = await msg.reply_photo(
                        photo=fid,
                        caption=cap,
                        caption_entities=cap_ent,
                    )
                if first_sent is None:
                    first_sent = m
                continue

            media: list[Any] = []
            for j, fid in enumerate(chunk):
                cap_j = _take_caption() if j == 0 else None
                cap_entities_j = _take_caption_entities() if j == 0 else ()
                media.append(
                    InputMediaPhoto(
                        media=fid,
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
        return first_sent
    except TelegramError:
        return None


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
