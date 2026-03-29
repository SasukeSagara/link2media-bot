"""Проверка доступа по списку user id."""

from __future__ import annotations

import uuid

from telegram import InlineQueryResultArticle, InputTextMessageContent, Update

from app.config import get_settings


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
        await msg.reply_text("Доступ к боту ограничен.")


async def deny_inline_answer(query) -> None:
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title="Нет доступа",
                description="Этот бот только для разрешённых пользователей",
                input_message_content=InputTextMessageContent(
                    message_text="Доступ к боту ограничен."
                ),
            )
        ],
        cache_time=0,
        is_personal=True,
    )
