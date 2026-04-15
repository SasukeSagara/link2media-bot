"""URL download and delivery orchestration (chat and inline)."""

from __future__ import annotations

import logging
import time
from pathlib import Path

from telegram import InlineQuery, Message, ReplyParameters
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from app.application.download_service import DownloadService
from app.application.errors import (
    DownloadError,
    DownloadTimeoutError,
    FileTooLargeError,
    download_error_metric_reason,
)
from app.config import get_settings
from app.infrastructure.observability.metrics import record_user_download_outcome
from app.domain.user_preferences import EffectiveUserPreferences
from app.infrastructure.queue import DownloadQueue
from app.infrastructure.sources.base import MediaSource
from app.presentation.telegram.caption import (
    build_caption_payload,
    delete_user_link_message,
    overflow_caption_separate_from_user_message,
    send_caption_reply_to,
)
from app.infrastructure.downloader.tiktok_fallback import (
    normalize_input_url,
    tiktok_caption_from_page_or_oembed,
    tiktok_oembed_title,
)
from app.infrastructure.media_cache import (
    MEDIA_CACHE_PROFILE_GALLERY,
    MEDIA_CACHE_PROFILE_VIDEO,
    MEDIA_CACHE_PROFILE_VIDEO_NOTE,
    MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
    media_url_fingerprint,
    resolve_media_cache_hit,
)
from app.infrastructure.media_cache.canonical import canonical_media_url
from app.presentation.telegram.delivery import (
    answer_inline_cached_gallery,
    answer_inline_cached_video,
    answer_inline_download_failed,
    answer_inline_gallery_hint,
    answer_inline_timeout,
    answer_inline_unavailable,
    answer_inline_user_error_message,
    answer_inline_video_too_large,
    gallery_paths_cacheable_as_photos,
    send_gallery_to_message,
    try_deliver_cached_gallery_chat,
    try_deliver_cached_video_chat,
    try_deliver_cached_video_note_chat,
    upload_photo_to_cache_or_user,
    upload_video_to_cache_or_user,
    upload_video_note_to_cache_or_user,
)
from app.presentation.telegram.handlers.common import prefs_service
from app.presentation.i18n import map_download_error_to_message, t
from app.presentation.telegram.video_note import prepare_video_note

logger = logging.getLogger(__name__)


def _put_media_cache(
    repo: object | None,
    url: str,
    pipeline_version: str,
    profile: str,
    file_ids: tuple[str, ...],
    *,
    caption: str | None = None,
) -> None:
    if repo is None or not file_ids:
        return
    repo.put(
        media_url_fingerprint(url),
        profile,
        pipeline_version,
        file_ids,
        caption=caption,
    )


async def run_chat_url_flow(
    context: ContextTypes.DEFAULT_TYPE,
    *,
    msg: Message,
    url: str,
    source: MediaSource,
    locale: str,
    user_id: int,
) -> None:
    dq: DownloadQueue = context.bot_data["download_queue"]
    service = DownloadService(dq)

    t0 = time.monotonic()
    recorded = False

    def _flow_done(success: bool, reason: str) -> None:
        nonlocal recorded
        if recorded:
            return
        recorded = True
        record_user_download_outcome(
            flow="chat",
            success=success,
            reason=reason,
            duration_sec=time.monotonic() - t0,
        )

    prefs = prefs_service(context).get_effective(user_id)
    s = get_settings()
    repo = context.bot_data.get("media_cache_repository")
    pv = s.media_cache_pipeline_version
    hit = resolve_media_cache_hit(
        repo, url, pv, prefer_video_note=prefs.prefer_video_note
    )
    if hit is not None:
        h = media_url_fingerprint(url)

        def _caption_for_cache_hit(*, video_note: bool = False):
            base_caption = None
            if prefs.send_original_caption:
                if hit.caption and hit.caption.strip():
                    base_caption = hit.caption.strip()
                else:
                    base_caption = tiktok_caption_from_page_or_oembed(url)
            cap = build_caption_payload(
                base_caption=base_caption,
                include_original_link=prefs.send_original_caption and prefs.send_original_link,
                original_url=url,
                link_text=t(locale, "original_link_text"),
                locale=locale,
                **({"media_max_utf16": 4096} if video_note else {}),
            )
            standalone = overflow_caption_separate_from_user_message(cap)
            return cap, standalone

        sent: Message | None = None
        caption_payload = None
        try:
            if hit.profile == MEDIA_CACHE_PROFILE_GALLERY:
                caption_payload, standalone = _caption_for_cache_hit()
                sent = await try_deliver_cached_gallery_chat(
                    msg,
                    list(hit.file_ids),
                    caption=caption_payload.text,
                    caption_entities=caption_payload.entities,
                    standalone=standalone,
                )
            elif hit.profile == MEDIA_CACHE_PROFILE_VIDEO:
                caption_payload, standalone = _caption_for_cache_hit()
                sent = await try_deliver_cached_video_chat(
                    msg,
                    hit.file_ids[0],
                    caption=caption_payload.text,
                    caption_entities=caption_payload.entities,
                    standalone=standalone,
                )
            elif hit.profile in (
                MEDIA_CACHE_PROFILE_VIDEO_NOTE,
                MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
            ):
                caption_payload, standalone = _caption_for_cache_hit(video_note=True)
                sent = await try_deliver_cached_video_note_chat(
                    msg,
                    hit.file_ids[0],
                    standalone=standalone,
                )
        except TelegramError:
            sent = None

        if sent is not None and caption_payload is not None:
            if hit.profile in (
                MEDIA_CACHE_PROFILE_VIDEO_NOTE,
                MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
            ):
                if caption_payload.text:
                    await sent.reply_text(
                        caption_payload.text,
                        entities=caption_payload.entities,
                        reply_parameters=ReplyParameters(sent.message_id),
                    )
            await send_caption_reply_to(sent, caption_payload)
            await delete_user_link_message(msg)
            _flow_done(True, "cache_hit")
            return
        if repo is not None:
            repo.delete(h, hit.profile, pv)

    try:
        result = await service.download(source, url, inline=False, user_id=user_id)
    except DownloadError as e:
        await msg.reply_text(map_download_error_to_message(e, locale))
        _flow_done(False, download_error_metric_reason(e))
        return

    prepared = service.prepare_message_result(
        result,
        send_original_caption=prefs.send_original_caption,
    )

    if prepared.kind == "gallery":
        caption_payload = build_caption_payload(
            base_caption=prepared.caption,
            include_original_link=prefs.send_original_caption and prefs.send_original_link,
            original_url=url,
            link_text=t(locale, "original_link_text"),
            locale=locale,
        )
        try:
            if not prepared.gallery_paths:
                await msg.reply_text(t(locale, "gallery_too_heavy"))
                _flow_done(False, "gallery_empty")
                return
            gallery_out = await send_gallery_to_message(
                msg,
                list(prepared.gallery_paths),
                caption=caption_payload.text,
                caption_entities=caption_payload.entities,
                locale=locale,
                standalone=overflow_caption_separate_from_user_message(caption_payload),
            )
            if gallery_out is not None and gallery_out.first_message is not None:
                n_paths = len(prepared.gallery_paths)
                n_ids = len(gallery_out.file_ids)
                ids_complete = n_ids == n_paths and n_ids > 0
                if (
                    repo is not None
                    and gallery_paths_cacheable_as_photos(list(prepared.gallery_paths))
                    and ids_complete
                ):
                    _put_media_cache(
                        repo,
                        url,
                        pv,
                        MEDIA_CACHE_PROFILE_GALLERY,
                        gallery_out.file_ids,
                        caption=result.meta.caption,
                    )
                    logger.info(
                        "chat: cache PUT gallery slides=%s key=%s…",
                        n_ids,
                        media_url_fingerprint(url)[:16],
                    )
                elif (
                    repo is not None
                    and gallery_paths_cacheable_as_photos(list(prepared.gallery_paths))
                    and not ids_complete
                ):
                    logger.warning(
                        "chat: gallery not written to cache: file_ids=%s slides=%s",
                        n_ids,
                        n_paths,
                    )
                await send_caption_reply_to(gallery_out.first_message, caption_payload)
                await delete_user_link_message(msg)
                _flow_done(True, "ok")
            else:
                _flow_done(False, "gallery_delivery_failed")
        finally:
            service.cleanup_result(result)
        return

    path = prepared.video_path
    if not path:
        await msg.reply_text(t(locale, "download_failed"))
        _flow_done(False, "no_media")
        return
    try:
        service.validate_video_size(path)
        sent_as_video_note = False
        if prefs.prefer_video_note and path.suffix.lower() == ".mp4":
            vn_payload = build_caption_payload(
                base_caption=prepared.caption,
                include_original_link=prefs.send_original_caption and prefs.send_original_link,
                original_url=url,
                link_text=t(locale, "original_link_text"),
                locale=locale,
                media_max_utf16=4096,
            )
            standalone_vn = overflow_caption_separate_from_user_message(vn_payload)
            video_note_path = await prepare_video_note(path)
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
                    include_original_link=prefs.send_original_caption and prefs.send_original_link,
                    original_url=url,
                    link_text=t(locale, "original_link_text"),
                    locale=locale,
                )
                standalone_fb = overflow_caption_separate_from_user_message(fb_payload)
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
                await send_caption_reply_to(sent_fb, fb_payload)
                await delete_user_link_message(msg)
                if sent_fb.video:
                    _put_media_cache(
                        repo,
                        url,
                        pv,
                        MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
                        (sent_fb.video.file_id,),
                        caption=result.meta.caption,
                    )
                _flow_done(True, "ok")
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
                await send_caption_reply_to(sent_note, vn_payload)
                await delete_user_link_message(msg)
                if sent_note.video_note:
                    _put_media_cache(
                        repo,
                        url,
                        pv,
                        MEDIA_CACHE_PROFILE_VIDEO_NOTE,
                        (sent_note.video_note.file_id,),
                        caption=result.meta.caption,
                    )
                _flow_done(True, "ok")
        else:
            caption_payload = build_caption_payload(
                base_caption=prepared.caption,
                include_original_link=prefs.send_original_caption and prefs.send_original_link,
                original_url=url,
                link_text=t(locale, "original_link_text"),
                locale=locale,
            )
            standalone = overflow_caption_separate_from_user_message(caption_payload)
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
            await send_caption_reply_to(sent_v, caption_payload)
            await delete_user_link_message(msg)
            if sent_v.video:
                _put_media_cache(
                    repo,
                    url,
                    pv,
                    MEDIA_CACHE_PROFILE_VIDEO,
                    (sent_v.video.file_id,),
                    caption=result.meta.caption,
                )
            _flow_done(True, "ok")
    except FileTooLargeError:
        await msg.reply_text(t(locale, "file_too_large"))
        _flow_done(False, FileTooLargeError.metric_reason)
    finally:
        if not recorded:
            _flow_done(False, "aborted")
        service.cleanup_result(result)


async def run_inline_query_flow(
    context: ContextTypes.DEFAULT_TYPE,
    *,
    q: InlineQuery,
    url: str,
    source: MediaSource,
    locale: str,
    prefs: EffectiveUserPreferences,
) -> None:
    dq: DownloadQueue = context.bot_data["download_queue"]
    service = DownloadService(dq)

    t0 = time.monotonic()
    recorded = False

    def _flow_done(success: bool, reason: str) -> None:
        nonlocal recorded
        if recorded:
            return
        recorded = True
        record_user_download_outcome(
            flow="inline",
            success=success,
            reason=reason,
            duration_sec=time.monotonic() - t0,
        )

    s = get_settings()
    repo = context.bot_data.get("media_cache_repository")
    pv = s.media_cache_pipeline_version
    hit = resolve_media_cache_hit(
        repo, url, pv, prefer_video_note=prefs.prefer_video_note
    )
    fp_short = media_url_fingerprint(url)[:16]
    canon_u = canonical_media_url(url)
    if hit is not None:
        logger.info(
            "inline: cache HIT profile=%s items=%s caption=%s key=%s…",
            hit.profile,
            len(hit.file_ids),
            bool(hit.caption),
            fp_short,
        )
    else:
        logger.info(
            "inline: cache MISS key=%s… repo=%s canon=%s",
            fp_short,
            "on" if repo is not None else "off",
            canon_u if len(canon_u) <= 160 else canon_u[:157] + "…",
        )

    if hit is not None:
        title_fb = t(locale, "inline_cached_video_title_fallback")
        cap_hit = (hit.caption or "").strip() or None
        if cap_hit:
            title = cap_hit.split("\n", 1)[0][:120]
        else:
            oet = (tiktok_oembed_title(normalize_input_url(url)) or "").strip() or None
            title = (oet[:120] if oet else title_fb)[:120]

        base_caption = None
        if prefs.send_original_caption:
            base_caption = cap_hit or tiktok_caption_from_page_or_oembed(url)

        caption_payload = build_caption_payload(
            base_caption=base_caption,
            include_original_link=prefs.send_original_caption and prefs.send_original_link,
            original_url=url,
            link_text=t(locale, "original_link_text"),
            locale=locale,
            for_inline=True,
        )
        h = media_url_fingerprint(url)
        try:
            if hit.profile == MEDIA_CACHE_PROFILE_GALLERY:
                await answer_inline_cached_gallery(
                    q,
                    list(hit.file_ids),
                    url=url,
                    title=title,
                    description=cap_hit,
                    caption=caption_payload.text,
                    caption_entities=caption_payload.entities,
                    locale=locale,
                )
            else:
                await answer_inline_cached_video(
                    q,
                    file_id=hit.file_ids[0],
                    title=title,
                    description=cap_hit,
                    caption=caption_payload.text,
                    caption_entities=caption_payload.entities,
                    locale=locale,
                )
            _flow_done(True, "cache_hit")
            return
        except TelegramError:
            if repo is not None:
                repo.delete(h, hit.profile, pv)

    logger.info(
        "inline: download (empty cache) timeout=%.1fs",
        s.inline_timeout_sec,
    )
    try:
        result = await service.download_with_timeout(
            source,
            url,
            inline=True,
            timeout_sec=s.inline_timeout_sec,
            user_id=q.from_user.id,
        )
    except DownloadTimeoutError:
        await answer_inline_timeout(q, url, locale=locale)
        _flow_done(False, DownloadTimeoutError.metric_reason)
        return
    except DownloadError as e:
        await answer_inline_user_error_message(
            q,
            error_message=map_download_error_to_message(e, locale),
            locale=locale,
        )
        _flow_done(False, download_error_metric_reason(e))
        return

    if result.kind == "gallery":
        paths = [p for p in result.gallery_paths if p.exists()]
        meta = result.meta
        if not paths:
            service.cleanup_result(result)
            await answer_inline_download_failed(q, url, locale=locale)
            _flow_done(False, "no_media")
            return
        bot = context.bot
        cache_id = s.cache_chat_id
        user_id = q.from_user.id
        caption_payload = build_caption_payload(
            base_caption=meta.caption if prefs.send_original_caption else None,
            include_original_link=prefs.send_original_caption and prefs.send_original_link,
            original_url=url,
            link_text=t(locale, "original_link_text"),
            locale=locale,
            for_inline=True,
        )
        title = (meta.title or t(locale, "inline_cached_video_title_fallback"))[:120]
        file_ids: list[str] = []
        if gallery_paths_cacheable_as_photos(paths):
            for p in paths:
                fid = await upload_photo_to_cache_or_user(
                    bot, p, cache_chat_id=cache_id, user_id=user_id
                )
                if not fid:
                    file_ids = []
                    break
                file_ids.append(fid)
        try:
            if len(file_ids) == len(paths) and repo is not None:
                _put_media_cache(
                    repo,
                    url,
                    pv,
                    MEDIA_CACHE_PROFILE_GALLERY,
                    tuple(file_ids),
                    caption=meta.caption,
                )
                logger.info(
                    "inline: cache PUT gallery slides=%s key=%s…",
                    len(file_ids),
                    media_url_fingerprint(url)[:16],
                )
            if file_ids:
                await answer_inline_cached_gallery(
                    q,
                    file_ids,
                    url=url,
                    title=title,
                    description=meta.caption,
                    caption=caption_payload.text,
                    caption_entities=caption_payload.entities,
                    locale=locale,
                )
                _flow_done(True, "ok")
            else:
                await answer_inline_gallery_hint(q, url, len(paths), locale=locale)
                _flow_done(True, "inline_gallery_hint")
        except TelegramError:
            if repo is not None:
                repo.delete(media_url_fingerprint(url), MEDIA_CACHE_PROFILE_GALLERY, pv)
            await answer_inline_gallery_hint(q, url, len(paths), locale=locale)
            _flow_done(True, "inline_gallery_hint")
        finally:
            service.cleanup_result(result)
        return

    path = result.video_path
    meta = result.meta
    if not path:
        await answer_inline_download_failed(q, url, locale=locale)
        _flow_done(False, "no_media")
        return

    cache_id = get_settings().cache_chat_id
    user_id = q.from_user.id

    try:
        try:
            service.validate_video_size(path)
        except FileTooLargeError:
            await answer_inline_video_too_large(q, url, locale=locale)
            _flow_done(False, FileTooLargeError.metric_reason)
            return

        file_id: str | None = None
        used_video_note_file_id = False
        prepared_inline_note_path: Path | None = None
        if prefs.prefer_video_note and path.suffix.lower() == ".mp4":
            prepared_inline_note_path = await prepare_video_note(path)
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
            _flow_done(False, "inline_unavailable")
            return

        caption_payload = build_caption_payload(
            base_caption=(meta.caption if prefs.send_original_caption else None),
            include_original_link=prefs.send_original_caption and prefs.send_original_link,
            original_url=url,
            link_text=t(locale, "original_link_text"),
            locale=locale,
            for_inline=True,
        )
        try:
            await answer_inline_cached_video(
                q,
                file_id=file_id,
                title=(meta.title or t(locale, "inline_cached_video_title_fallback")),
                description=meta.caption,
                caption=caption_payload.text,
                caption_entities=caption_payload.entities,
                locale=locale,
            )
            if repo is not None:
                if used_video_note_file_id:
                    _put_media_cache(
                        repo,
                        url,
                        pv,
                        MEDIA_CACHE_PROFILE_VIDEO_NOTE,
                        (file_id,),
                        caption=meta.caption,
                    )
                else:
                    _put_media_cache(
                        repo,
                        url,
                        pv,
                        MEDIA_CACHE_PROFILE_VIDEO,
                        (file_id,),
                        caption=meta.caption,
                    )
            _flow_done(True, "ok")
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
                _flow_done(False, "inline_unavailable")
                return
            await answer_inline_cached_video(
                q,
                file_id=fallback_file_id,
                title=(meta.title or t(locale, "inline_cached_video_title_fallback")),
                description=meta.caption,
                caption=caption_payload.text,
                caption_entities=caption_payload.entities,
                locale=locale,
            )
            if repo is not None:
                _put_media_cache(
                    repo,
                    url,
                    pv,
                    MEDIA_CACHE_PROFILE_VIDEO_NOTE_FALLBACK,
                    (fallback_file_id,),
                    caption=meta.caption,
                )
            _flow_done(True, "ok")
        finally:
            if prepared_inline_note_path and prepared_inline_note_path != path:
                try:
                    prepared_inline_note_path.unlink(missing_ok=True)
                except OSError:
                    pass
    finally:
        if not recorded:
            _flow_done(False, "aborted")
        service.cleanup_result(result)
