"""Обработчики Telegram: команды, сообщения, inline."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from app.access import deny_inline_answer, deny_message, is_user_allowed
from app.application.download_service import DownloadService
from app.application.user_preferences_service import UserPreferencesService
from app.application.errors import (
    DownloadError,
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
    upload_video_note_to_cache_or_user,
)
from app.infrastructure.queue.download_queue import DownloadQueue
from app.infrastructure.sources.registry import resolve_url_from_text

_SETTINGS_CAPTION = "settings:toggle:caption"
_SETTINGS_VIDEO_NOTE = "settings:toggle:video_note"
_SETTINGS_RESET = "settings:reset"
logger = logging.getLogger(__name__)


def _prefs_service(context: ContextTypes.DEFAULT_TYPE) -> UserPreferencesService:
    svc = context.bot_data.get("user_preferences_service")
    if not isinstance(svc, UserPreferencesService):
        raise RuntimeError("UserPreferencesService не инициализирован")
    return svc


def _settings_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Оригинальный caption: переключить", callback_data=_SETTINGS_CAPTION)],
            [InlineKeyboardButton("Video note: переключить", callback_data=_SETTINGS_VIDEO_NOTE)],
            [InlineKeyboardButton("Сбросить в дефолт", callback_data=_SETTINGS_RESET)],
        ]
    )


def _state_icon(value: bool) -> str:
    return "ON" if value else "OFF"


def _render_settings_text(
    *,
    send_original_caption: bool,
    prefer_video_note: bool,
) -> str:
    return (
        "Персональные настройки:\n\n"
        f"- SEND_ORIGINAL_CAPTION: {_state_icon(send_original_caption)}\n"
        f"- PREFER_VIDEO_NOTE: {_state_icon(prefer_video_note)} (inline: experimental, fallback)\n\n"
        "Примечание: в inline бот сначала пробует режим кружка, "
        "а при несовместимости автоматически отправляет обычное видео."
    )


def _build_video_note_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.videonote.mp4")


def _prepare_video_note_sync(source_path: Path) -> Path | None:
    if shutil.which("ffmpeg") is None:
        return None
    out_path = _build_video_note_path(source_path)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(source_path),
        "-vf",
        "crop='min(iw,ih)':'min(iw,ih)':'(iw-min(iw,ih))/2':'(ih-min(iw,ih))/2',scale=240:240",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if proc.returncode != 0 or not out_path.exists():
        return None
    return out_path


async def _prepare_video_note(source_path: Path) -> Path | None:
    return await asyncio.to_thread(_prepare_video_note_sync, source_path)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg:
        return
    uid = update.effective_user.id if update.effective_user else None
    if not is_user_allowed(uid):
        await msg.reply_text("Доступ к боту ограничен.")
        return

    s = get_settings()
    cache_hint = ""
    if s.cache_chat_id is None:
        cache_hint = (
            "\n\nДля стабильного inline задайте TELEGRAM_CACHE_CHAT_ID "
            "(канал/группа, бот — админ), иначе inline использует ваш ЛС "
            "(нужен /start у бота)."
        )
    await msg.reply_text(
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


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg:
        return
    uid = update.effective_user.id if update.effective_user else None
    if not is_user_allowed(uid):
        await deny_message(update)
        return
    if uid is None:
        return
    prefs = _prefs_service(context).get_effective(uid)
    await msg.reply_text(
        _render_settings_text(
            send_original_caption=prefs.send_original_caption,
            prefer_video_note=prefs.prefer_video_note,
        ),
        reply_markup=_settings_markup(),
    )


async def on_settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not q:
        return
    uid = q.from_user.id if q.from_user else None
    if not is_user_allowed(uid):
        await q.answer("Доступ ограничен.", show_alert=True)
        return
    if uid is None:
        await q.answer()
        return
    svc = _prefs_service(context)
    if q.data == _SETTINGS_CAPTION:
        prefs = svc.toggle_send_original_caption(uid)
        await q.answer("SEND_ORIGINAL_CAPTION обновлён")
    elif q.data == _SETTINGS_VIDEO_NOTE:
        prefs = svc.toggle_prefer_video_note(uid)
        await q.answer("PREFER_VIDEO_NOTE обновлён")
    elif q.data == _SETTINGS_RESET:
        prefs = svc.reset_overrides(uid)
        await q.answer("Оверрайды сброшены")
    else:
        await q.answer()
        return

    await q.edit_message_text(
        _render_settings_text(
            send_original_caption=prefs.send_original_caption,
            prefer_video_note=prefs.prefer_video_note,
        ),
        reply_markup=_settings_markup(),
    )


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

    if uid is None:
        return
    try:
        result = await service.download(source, url, inline=False)
    except DownloadError as e:
        await msg.reply_text(map_download_error_to_message(e))
        return

    prefs = _prefs_service(context).get_effective(uid)
    prepared = service.prepare_message_result(
        result,
        send_original_caption=prefs.send_original_caption,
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
        sent_as_video_note = False
        if prefs.prefer_video_note and path.suffix.lower() == ".mp4":
            video_note_path = await _prepare_video_note(path)
            try:
                send_path = video_note_path or path
                with send_path.open("rb") as f:
                    await msg.reply_video_note(video_note=f)
                sent_as_video_note = True
            except TelegramError:
                logger.info("video_note fallback: Telegram rejected format for %s", path.name)
                await msg.reply_text(
                    "Не удалось отправить как video note (обычно нужен квадратный mp4), "
                    "отправляю обычным видео."
                )
                with path.open("rb") as f:
                    await msg.reply_video(
                        video=f,
                        supports_streaming=True,
                        caption=prepared.caption,
                    )
            finally:
                if video_note_path and video_note_path != path:
                    try:
                        video_note_path.unlink(missing_ok=True)
                    except OSError:
                        pass
        else:
            with path.open("rb") as f:
                await msg.reply_video(
                    video=f,
                    supports_streaming=True,
                    caption=prepared.caption,
                )
        if sent_as_video_note and prepared.caption:
            await msg.reply_text(prepared.caption)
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
    if uid is None:
        return

    prefs = _prefs_service(context).get_effective(uid)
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
            timeout_sec=get_settings().inline_timeout_sec,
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

    cache_id = get_settings().cache_chat_id
    user_id = q.from_user.id

    try:
        try:
            service.validate_video_size(path)
        except FileTooLargeError:
            await answer_inline_video_too_large(q, url)
            return

        file_id: str | None = None
        used_video_note_file_id = False
        prepared_inline_note_path: Path | None = None
        if prefs.prefer_video_note and path.suffix.lower() == ".mp4":
            prepared_inline_note_path = await _prepare_video_note(path)
            note_source = prepared_inline_note_path or path
            file_id = await upload_video_note_to_cache_or_user(
                context.bot,
                note_source,
                cache_chat_id=cache_id,
                user_id=user_id,
            )
            used_video_note_file_id = file_id is not None

        if file_id is None:
            file_id = await upload_video_to_cache_or_user(
                context.bot,
                path,
                cache_chat_id=cache_id,
                user_id=user_id,
            )
        if file_id is None:
            await answer_inline_unavailable(q, url)
            return

        cap = meta.caption if prefs.send_original_caption else None
        try:
            await answer_inline_cached_video(
                q,
                file_id=file_id,
                title=(meta.title or "Видео"),
                description=meta.description,
                caption=cap,
            )
        except TelegramError:
            if not used_video_note_file_id:
                raise
            fallback_file_id = await upload_video_to_cache_or_user(
                context.bot,
                path,
                cache_chat_id=cache_id,
                user_id=user_id,
            )
            if fallback_file_id is None:
                await answer_inline_unavailable(q, url)
                return
            await answer_inline_cached_video(
                q,
                file_id=fallback_file_id,
                title=(meta.title or "Видео"),
                description=meta.description,
                caption=cap,
            )
        finally:
            if prepared_inline_note_path and prepared_inline_note_path != path:
                try:
                    prepared_inline_note_path.unlink(missing_ok=True)
                except OSError:
                    pass
    finally:
        service.cleanup_result(result)
