"""Команды start/help и обработка текста / inline по URL."""

from __future__ import annotations

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from app.access import deny_inline_answer, deny_message, is_user_allowed
from app.config import get_settings
from app.infrastructure.media_cache.canonical import text_may_contain_incomplete_link
from app.presentation.i18n import effective_locale_for_telegram_user, t
from app.presentation.telegram.download_flow import run_chat_url_flow, run_inline_query_flow
from app.presentation.telegram.delivery import (
    answer_inline_empty_query,
    answer_inline_user_error_message,
)
from app.infrastructure.sources import resolve_url_from_text

from .common import prefs_service, resolve_locale


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg:
        return
    uid = update.effective_user.id if update.effective_user else None
    tg_locale = update.effective_user.language_code if update.effective_user else None
    if not is_user_allowed(uid):
        await msg.reply_text(
            t(effective_locale_for_telegram_user(tg_locale), "access_limited")
        )
        return
    if uid is None:
        return
    locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)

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
        s = get_settings()
        if s.hint_on_suspicious_url_text and text_may_contain_incomplete_link(msg.text):
            loc = (
                resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
                if uid is not None
                else effective_locale_for_telegram_user(tg_locale)
            )
            await msg.reply_text(t(loc, "hint_send_full_link"))
        return
    url, source = resolved

    await msg.chat.send_action(ChatAction.UPLOAD_DOCUMENT)
    if uid is None:
        return
    locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    rl = context.bot_data.get("rate_limiter")
    if rl is not None and not await rl.allow(uid):
        await msg.reply_text(t(locale, "err_rate_limited"))
        return
    await run_chat_url_flow(
        context,
        msg=msg,
        url=url,
        source=source,
        locale=locale,
        user_id=uid,
    )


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

    locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    prefs = prefs_service(context).get_effective(uid)
    query = (q.query or "").strip()
    resolved = resolve_url_from_text(query)
    if not resolved:
        await answer_inline_empty_query(q, locale=locale)
        return

    url, source = resolved
    rl = context.bot_data.get("rate_limiter")
    if rl is not None and not await rl.allow(uid):
        await answer_inline_user_error_message(
            q,
            error_message=t(locale, "err_rate_limited"),
            locale=locale,
        )
        return
    await run_inline_query_flow(
        context,
        q=q,
        url=url,
        source=source,
        locale=locale,
        prefs=prefs,
    )
