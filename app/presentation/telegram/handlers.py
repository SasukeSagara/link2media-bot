"""Обработчики Telegram: команды, сообщения, inline."""

from __future__ import annotations

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from app.access import deny_inline_answer, deny_message, is_user_allowed
from app.application.download_service import DownloadService
from app.application.errors import (
    DownloadTimeoutError,
    FileTooLargeError,
    map_download_error_to_message,
)
from app.config import get_settings
from app.presentation.telegram.delivery import (
    answer_inline_cached_video,
    answer_inline_download_failed,
    answer_inline_empty_query,
    answer_inline_gallery_hint,
    answer_inline_timeout,
    answer_inline_unavailable,
    answer_inline_video_too_large,
    send_gallery_to_message,
    upload_video_to_cache_or_user,
)
from app.infrastructure.queue.download_queue import DownloadQueue
from app.infrastructure.sources.registry import resolve_url_from_text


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
            await send_gallery_to_message(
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
        await answer_inline_empty_query(q)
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
        await answer_inline_timeout(q, url)
        return

    if result.kind == "gallery":
        service.cleanup_result(result)
        n = len(result.gallery_paths)
        await answer_inline_gallery_hint(q, url, n)
        return

    path = result.video_path
    meta = result.meta
    if not path:
        await answer_inline_download_failed(q, url)
        return

    cache_id = s.cache_chat_id
    user_id = q.from_user.id

    try:
        try:
            service.validate_video_size(path)
        except FileTooLargeError:
            await answer_inline_video_too_large(q, url)
            return

        file_id = await upload_video_to_cache_or_user(
            context.bot,
            path,
            cache_chat_id=cache_id,
            user_id=user_id,
        )
        if file_id is None:
            await answer_inline_unavailable(q, url)
            return

        cap = meta.caption if s.send_original_caption else None
        await answer_inline_cached_video(
            q,
            file_id=file_id,
            title=(meta.title or "Видео"),
            description=meta.description,
            caption=cap,
        )
    finally:
        service.cleanup_result(result)
