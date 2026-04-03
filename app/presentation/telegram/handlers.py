"""Обработчики Telegram: команды, сообщения, inline."""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyParameters, Update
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
from app.presentation.telegram.caption import CaptionPayload, build_caption_payload
from app.presentation.telegram.i18n import (
    locale_label,
    map_download_error_to_message,
    normalize_locale_code,
    t,
)
from app.infrastructure.queue.download_queue import DownloadQueue
from app.infrastructure.sources.registry import resolve_url_from_text

_SETTINGS_CAPTION = "settings:toggle:caption"
_SETTINGS_VIDEO_NOTE = "settings:toggle:video_note"
_SETTINGS_RESET = "settings:reset"
_SETTINGS_LANGUAGE = "settings:toggle:language"
logger = logging.getLogger(__name__)


def _prefs_service(context: ContextTypes.DEFAULT_TYPE) -> UserPreferencesService:
    svc = context.bot_data.get("user_preferences_service")
    if not isinstance(svc, UserPreferencesService):
        raise RuntimeError("UserPreferencesService не инициализирован")
    return svc


def _resolve_locale(
    context: ContextTypes.DEFAULT_TYPE,
    *,
    user_id: int,
    telegram_language_code: str | None,
) -> str:
    return _prefs_service(context).resolve_locale(user_id, telegram_language_code)


def _resolve_default_locale() -> str:
    settings = get_settings()
    default_locale = normalize_locale_code(settings.default_locale) or "en"
    if default_locale in settings.supported_locales:
        return default_locale
    if settings.supported_locales:
        return sorted(settings.supported_locales)[0]
    return "en"


def _resolve_alternate_locale(
    *,
    current_locale: str,
    telegram_language_code: str | None,
) -> str | None:
    settings = get_settings()
    region_locale = normalize_locale_code(telegram_language_code)
    if region_locale and region_locale in settings.supported_locales and region_locale != current_locale:
        return region_locale
    default_locale = _resolve_default_locale()
    if default_locale != current_locale:
        return default_locale
    return None


def _settings_markup(locale: str, alt_locale: str | None) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(t(locale, "settings_btn_caption"), callback_data=_SETTINGS_CAPTION)],
        [InlineKeyboardButton(t(locale, "settings_btn_video_note"), callback_data=_SETTINGS_VIDEO_NOTE)],
    ]
    if alt_locale:
        alt_name, alt_flag = locale_label(alt_locale)
        rows.append(
            [
                InlineKeyboardButton(
                    t(locale, "settings_btn_switch_to", name=alt_name, flag=alt_flag),
                    callback_data=_SETTINGS_LANGUAGE,
                )
            ]
        )
    rows.append([InlineKeyboardButton(t(locale, "settings_btn_reset"), callback_data=_SETTINGS_RESET)])
    return InlineKeyboardMarkup(rows)


def _state_icon(value: bool) -> str:
    return "ON" if value else "OFF"


def _render_settings_text(
    *,
    locale: str,
    send_original_caption: bool,
    prefer_video_note: bool,
) -> str:
    language_name, language_flag = locale_label(locale)
    return "\n".join(
        [
            t(locale, "settings_title"),
            "",
            t(locale, "settings_caption_line", state=_state_icon(send_original_caption)),
            t(locale, "settings_video_note_line", state=_state_icon(prefer_video_note)),
            t(locale, "settings_language_line", name=language_name, flag=language_flag),
            "",
            t(locale, "settings_note"),
        ]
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
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-vf",
        "crop='min(iw,ih)':'min(iw,ih)':'(iw-min(iw,ih))/2':'(ih-min(iw,ih))/2',scale=240:240",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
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


def _overflow_caption_separate_from_user_message(payload: CaptionPayload) -> bool:
    """Длинный текст уходит отдельными сообщениями — медиа без reply на сообщение со ссылкой."""
    return payload.text is None and bool(payload.continuation)


async def _send_caption_reply_to(sent: Message, payload: CaptionPayload) -> None:
    """Продолжение подписи — ответом на сообщение с медиа (не на сообщение пользователя)."""
    if not payload.continuation:
        return
    logger.info(
        "caption overflow: %d reply chunk(s) → message_id=%s chat=%s",
        len(payload.continuation),
        sent.message_id,
        sent.chat_id,
    )
    # В личке PTB по умолчанию не ставит reply_to (см. Message._do_quote + Chat.PRIVATE).
    reply_parameters = ReplyParameters(sent.message_id)
    for text, entities in payload.continuation:
        try:
            await sent.reply_text(
                text,
                entities=entities,
                reply_parameters=reply_parameters,
            )
        except TelegramError:
            logger.exception(
                "не удалось отправить chunk подписи (reply к message_id=%s)",
                sent.message_id,
            )


async def _delete_user_link_message(msg: Message) -> None:
    """Убирает сообщение со ссылкой — в чате остаются только контент и подпись от бота."""
    try:
        await msg.delete()
    except TelegramError:
        logger.debug("не удалось удалить сообщение пользователя со ссылкой")


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg:
        return
    uid = update.effective_user.id if update.effective_user else None
    tg_locale = update.effective_user.language_code if update.effective_user else None
    if not is_user_allowed(uid):
        await msg.reply_text(t("en", "access_limited"))
        return
    if uid is None:
        return
    locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)

    s = get_settings()
    cache_hint = ""
    if s.cache_chat_id is None:
        cache_hint = t(locale, "cache_hint")
    await msg.reply_text(
        t(locale, "send_link_help")
        % (context.bot.username or "bot",)
        + cache_hint
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg:
        return
    uid = update.effective_user.id if update.effective_user else None
    tg_locale = update.effective_user.language_code if update.effective_user else None
    if not is_user_allowed(uid):
        await deny_message(update)
        return
    if uid is None:
        return
    locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    alt_locale = _resolve_alternate_locale(current_locale=locale, telegram_language_code=tg_locale)
    prefs = _prefs_service(context).get_effective(uid)
    await msg.reply_text(
        _render_settings_text(
            locale=locale,
            send_original_caption=prefs.send_original_caption,
            prefer_video_note=prefs.prefer_video_note,
        ),
        reply_markup=_settings_markup(locale, alt_locale),
    )


async def on_settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not q:
        return
    uid = q.from_user.id if q.from_user else None
    tg_locale = q.from_user.language_code if q.from_user else None
    if not is_user_allowed(uid):
        await q.answer(t("en", "access_limited"), show_alert=True)
        return
    if uid is None:
        await q.answer()
        return
    svc = _prefs_service(context)
    locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    if q.data == _SETTINGS_CAPTION:
        prefs = svc.toggle_send_original_caption(uid)
        await q.answer(t(locale, "settings_updated_caption"))
    elif q.data == _SETTINGS_VIDEO_NOTE:
        prefs = svc.toggle_prefer_video_note(uid)
        await q.answer(t(locale, "settings_updated_video_note"))
    elif q.data == _SETTINGS_LANGUAGE:
        alt_locale = _resolve_alternate_locale(
            current_locale=locale,
            telegram_language_code=tg_locale,
        )
        if not alt_locale:
            await q.answer(t(locale, "settings_no_alt_language"))
            return
        prefs = svc.set_language_override(uid, alt_locale)
        locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
        switched_name, switched_flag = locale_label(locale)
        await q.answer(t(locale, "settings_language_switched", name=switched_name, flag=switched_flag))
    elif q.data == _SETTINGS_RESET:
        prefs = svc.reset_overrides(uid)
        locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
        await q.answer(t(locale, "settings_reset_done"))
    else:
        await q.answer()
        return

    locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    alt_locale = _resolve_alternate_locale(current_locale=locale, telegram_language_code=tg_locale)
    await q.edit_message_text(
        _render_settings_text(
            locale=locale,
            send_original_caption=prefs.send_original_caption,
            prefer_video_note=prefs.prefer_video_note,
        ),
        reply_markup=_settings_markup(locale, alt_locale),
    )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg or not msg.text:
        return
    uid = update.effective_user.id if update.effective_user else None
    tg_locale = update.effective_user.language_code if update.effective_user else None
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
    locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    try:
        result = await service.download(source, url, inline=False)
    except DownloadError as e:
        await msg.reply_text(map_download_error_to_message(e, locale))
        return

    prefs = _prefs_service(context).get_effective(uid)
    s = get_settings()
    prepared = service.prepare_message_result(
        result,
        send_original_caption=prefs.send_original_caption,
    )

    if prepared.kind == "gallery":
        caption_payload = build_caption_payload(
            base_caption=prepared.caption,
            include_original_link=prefs.send_original_caption and s.send_original_link,
            original_url=url,
            link_text=t(locale, "original_link_text"),
        )
        try:
            if not prepared.gallery_paths:
                await msg.reply_text(
                    t(locale, "gallery_too_heavy")
                )
                return
            sent = await send_gallery_to_message(
                msg,
                list(prepared.gallery_paths),
                caption=caption_payload.text,
                caption_entities=caption_payload.entities,
                locale=locale,
                standalone=_overflow_caption_separate_from_user_message(caption_payload),
            )
            if sent is not None:
                await _send_caption_reply_to(sent, caption_payload)
                await _delete_user_link_message(msg)
        finally:
            service.cleanup_result(result)
        return

    path = prepared.video_path
    if not path:
        await msg.reply_text(t(locale, "download_failed"))
        return
    try:
        service.validate_video_size(path)
        sent_as_video_note = False
        if prefs.prefer_video_note and path.suffix.lower() == ".mp4":
            vn_payload = build_caption_payload(
                base_caption=prepared.caption,
                include_original_link=prefs.send_original_caption and s.send_original_link,
                original_url=url,
                link_text=t(locale, "original_link_text"),
                media_max_utf16=4096,
            )
            standalone_vn = _overflow_caption_separate_from_user_message(vn_payload)
            video_note_path = await _prepare_video_note(path)
            try:
                send_path = video_note_path or path
                with send_path.open("rb") as f:
                    if standalone_vn:
                        sent_note = await msg.get_bot().send_video_note(
                            chat_id=msg.chat_id,
                            message_thread_id=msg.message_thread_id,
                            video_note=f,
                        )
                    else:
                        sent_note = await msg.reply_video_note(video_note=f)
                sent_as_video_note = True
            except TelegramError:
                logger.info("video_note fallback: Telegram rejected format for %s", path.name)
                await msg.get_bot().send_message(
                    chat_id=msg.chat_id,
                    message_thread_id=msg.message_thread_id,
                    text=t(locale, "video_note_fallback"),
                )
                fb_payload = build_caption_payload(
                    base_caption=prepared.caption,
                    include_original_link=prefs.send_original_caption and s.send_original_link,
                    original_url=url,
                    link_text=t(locale, "original_link_text"),
                )
                standalone_fb = _overflow_caption_separate_from_user_message(fb_payload)
                with path.open("rb") as f:
                    if standalone_fb:
                        sent_fb = await msg.get_bot().send_video(
                            chat_id=msg.chat_id,
                            message_thread_id=msg.message_thread_id,
                            video=f,
                            supports_streaming=True,
                            caption=None,
                        )
                    else:
                        sent_fb = await msg.reply_video(
                            video=f,
                            supports_streaming=True,
                            caption=fb_payload.text,
                            caption_entities=fb_payload.entities,
                        )
                await _send_caption_reply_to(sent_fb, fb_payload)
                await _delete_user_link_message(msg)
            finally:
                if video_note_path and video_note_path != path:
                    try:
                        video_note_path.unlink(missing_ok=True)
                    except OSError:
                        pass
            if sent_as_video_note:
                if vn_payload.text:
                    await sent_note.reply_text(
                        vn_payload.text,
                        entities=vn_payload.entities,
                        reply_parameters=ReplyParameters(sent_note.message_id),
                    )
                await _send_caption_reply_to(sent_note, vn_payload)
                await _delete_user_link_message(msg)
        else:
            caption_payload = build_caption_payload(
                base_caption=prepared.caption,
                include_original_link=prefs.send_original_caption and s.send_original_link,
                original_url=url,
                link_text=t(locale, "original_link_text"),
            )
            standalone = _overflow_caption_separate_from_user_message(caption_payload)
            with path.open("rb") as f:
                if standalone:
                    sent_v = await msg.get_bot().send_video(
                        chat_id=msg.chat_id,
                        message_thread_id=msg.message_thread_id,
                        video=f,
                        supports_streaming=True,
                        caption=None,
                    )
                else:
                    sent_v = await msg.reply_video(
                        video=f,
                        supports_streaming=True,
                        caption=caption_payload.text,
                        caption_entities=caption_payload.entities,
                    )
            await _send_caption_reply_to(sent_v, caption_payload)
            await _delete_user_link_message(msg)
    except FileTooLargeError:
        await msg.reply_text(t(locale, "file_too_large"))
    finally:
        service.cleanup_result(result)


async def on_inline_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.inline_query
    if not q:
        return
    uid = q.from_user.id if q.from_user else None
    tg_locale = q.from_user.language_code if q.from_user else None
    if not is_user_allowed(uid):
        await deny_inline_answer(q)
        return
    if uid is None:
        return

    locale = _resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    prefs = _prefs_service(context).get_effective(uid)
    query = (q.query or "").strip()
    resolved = resolve_url_from_text(query)
    if not resolved:
        await answer_inline_empty_query(q, locale=locale)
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
        await answer_inline_timeout(q, url, locale=locale)
        return

    if result.kind == "gallery":
        service.cleanup_result(result)
        n = len(result.gallery_paths)
        await answer_inline_gallery_hint(q, url, n, locale=locale)
        return

    path = result.video_path
    meta = result.meta
    if not path:
        await answer_inline_download_failed(q, url, locale=locale)
        return

    cache_id = get_settings().cache_chat_id
    user_id = q.from_user.id

    try:
        try:
            service.validate_video_size(path)
        except FileTooLargeError:
            await answer_inline_video_too_large(q, url, locale=locale)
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
            await answer_inline_unavailable(q, url, locale=locale)
            return

        s = get_settings()
        caption_payload = build_caption_payload(
            base_caption=(meta.caption if prefs.send_original_caption else None),
            include_original_link=prefs.send_original_caption and s.send_original_link,
            original_url=url,
            link_text=t(locale, "original_link_text"),
        )
        try:
            await answer_inline_cached_video(
                q,
                file_id=file_id,
                title=(meta.title or t(locale, "inline_cached_video_title_fallback")),
                description=meta.description,
                caption=caption_payload.text,
                caption_entities=caption_payload.entities,
                locale=locale,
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
                await answer_inline_unavailable(q, url, locale=locale)
                return
            await answer_inline_cached_video(
                q,
                file_id=fallback_file_id,
                title=(meta.title or t(locale, "inline_cached_video_title_fallback")),
                description=meta.description,
                caption=caption_payload.text,
                caption_entities=caption_payload.entities,
                locale=locale,
            )
        finally:
            if prepared_inline_note_path and prepared_inline_note_path != path:
                try:
                    prepared_inline_note_path.unlink(missing_ok=True)
                except OSError:
                    pass
    finally:
        service.cleanup_result(result)
