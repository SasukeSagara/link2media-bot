"""Access check against allowlisted user IDs."""

from __future__ import annotations

import uuid

from telegram import InlineQueryResultArticle, InputTextMessageContent, Update

from app.config import get_settings
from app.presentation.i18n import effective_locale_for_telegram_user, t
from app.presentation.telegram.delivery import answer_inline_query_safe


def is_user_allowed(user_id: int | None) -> bool:
    if user_id is None:
        return False
    allowed = get_settings().allowed_user_ids
    if allowed is None:
        return True
    return user_id in allowed


async def deny_message(update: Update) -> None:
    msg = update.effective_message
    if msg:
        loc = effective_locale_for_telegram_user(
            update.effective_user.language_code if update.effective_user else None
        )
        await msg.reply_text(t(loc, "access_limited"))


async def deny_inline_answer(query) -> None:
    loc = effective_locale_for_telegram_user(
        query.from_user.language_code if query.from_user else None
    )
    await answer_inline_query_safe(
        query,
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title=t(loc, "access_denied_inline_title"),
                description=t(loc, "access_denied_inline_desc"),
                input_message_content=InputTextMessageContent(
                    message_text=t(loc, "access_limited")
                ),
            )
        ],
        cache_time=0,
        is_personal=True,
    )
