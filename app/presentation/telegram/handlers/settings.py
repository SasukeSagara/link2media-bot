"""/settings command and callback keyboard."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from app.access import deny_message, is_user_allowed
from app.presentation.i18n import effective_locale_for_telegram_user, locale_label, t

from .common import (
    prefs_service,
    resolve_alternate_locale,
    resolve_locale,
)

_SETTINGS_CAPTION = "settings:toggle:caption"
_SETTINGS_LINK = "settings:toggle:link"
_SETTINGS_VIDEO_NOTE = "settings:toggle:video_note"
_SETTINGS_RESET = "settings:reset"
_SETTINGS_LANGUAGE = "settings:toggle:language"


def _settings_markup(locale: str, alt_locale: str | None) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(t(locale, "settings_btn_caption"), callback_data=_SETTINGS_CAPTION)],
        [InlineKeyboardButton(t(locale, "settings_btn_link"), callback_data=_SETTINGS_LINK)],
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


def _state_label(locale: str, value: bool) -> str:
    return t(locale, "settings_state_on" if value else "settings_state_off")


def _render_settings_text(
    *,
    locale: str,
    send_original_caption: bool,
    send_original_link: bool,
    prefer_video_note: bool,
) -> str:
    language_name, language_flag = locale_label(locale)
    return "\n".join(
        [
            t(locale, "settings_title"),
            "",
            t(
                locale,
                "settings_caption_line",
                state=_state_label(locale, send_original_caption),
            ),
            t(
                locale,
                "settings_link_line",
                state=_state_label(locale, send_original_link),
            ),
            t(
                locale,
                "settings_video_note_line",
                state=_state_label(locale, prefer_video_note),
            ),
            t(locale, "settings_language_line", name=language_name, flag=language_flag),
            "",
            t(locale, "settings_note"),
        ]
    )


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
    locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    alt_locale = resolve_alternate_locale(current_locale=locale, telegram_language_code=tg_locale)
    prefs = prefs_service(context).get_effective(uid)
    await msg.reply_text(
        _render_settings_text(
            locale=locale,
            send_original_caption=prefs.send_original_caption,
            send_original_link=prefs.send_original_link,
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
        await q.answer(
            t(effective_locale_for_telegram_user(tg_locale), "access_limited"),
            show_alert=True,
        )
        return
    if uid is None:
        await q.answer()
        return
    svc = prefs_service(context)
    locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    if q.data == _SETTINGS_CAPTION:
        prefs = svc.toggle_send_original_caption(uid)
        await q.answer(t(locale, "settings_updated_caption"))
    elif q.data == _SETTINGS_LINK:
        prefs = svc.toggle_send_original_link(uid)
        await q.answer(t(locale, "settings_updated_link"))
    elif q.data == _SETTINGS_VIDEO_NOTE:
        prefs = svc.toggle_prefer_video_note(uid)
        await q.answer(t(locale, "settings_updated_video_note"))
    elif q.data == _SETTINGS_LANGUAGE:
        alt_locale = resolve_alternate_locale(
            current_locale=locale,
            telegram_language_code=tg_locale,
        )
        if not alt_locale:
            await q.answer(t(locale, "settings_no_alt_language"))
            return
        prefs = svc.set_language_override(uid, alt_locale)
        locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
        switched_name, switched_flag = locale_label(locale)
        await q.answer(t(locale, "settings_language_switched", name=switched_name, flag=switched_flag))
    elif q.data == _SETTINGS_RESET:
        prefs = svc.reset_overrides(uid)
        locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
        await q.answer(t(locale, "settings_reset_done"))
    else:
        await q.answer()
        return

    locale = resolve_locale(context, user_id=uid, telegram_language_code=tg_locale)
    alt_locale = resolve_alternate_locale(current_locale=locale, telegram_language_code=tg_locale)
    await q.edit_message_text(
        _render_settings_text(
            locale=locale,
            send_original_caption=prefs.send_original_caption,
            send_original_link=prefs.send_original_link,
            prefer_video_note=prefs.prefer_video_note,
        ),
        reply_markup=_settings_markup(locale, alt_locale),
    )
