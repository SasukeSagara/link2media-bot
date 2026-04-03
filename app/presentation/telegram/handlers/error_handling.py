"""Глобальный обработчик ошибок Application и уведомление пользователя."""

from __future__ import annotations

import logging
import uuid

from telegram import InlineQueryResultArticle, InputTextMessageContent, Message, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from app.application.errors import DownloadError
from app.application.user_preferences_service import UserPreferencesService
from app.presentation.i18n import (
    effective_locale_for_telegram_user,
    map_download_error_to_message,
    t,
)
from app.presentation.telegram.delivery import answer_inline_query_safe

logger = logging.getLogger(__name__)


def _resolve_error_locale(context: ContextTypes.DEFAULT_TYPE, update: Update) -> str:
    user = update.effective_user
    if user is None:
        return "en"
    svc = context.bot_data.get("user_preferences_service")
    if isinstance(svc, UserPreferencesService):
        return svc.resolve_locale(user.id, user.language_code)
    return effective_locale_for_telegram_user(user.language_code)


async def on_application_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Логирует исключение; по возможности отвечает пользователю на его языке."""
    err = context.error
    logger.exception("Необработанное исключение при обработке update", exc_info=err)

    if not isinstance(update, Update):
        return

    locale = _resolve_error_locale(context, update)
    if isinstance(err, DownloadError):
        message_text = map_download_error_to_message(err, locale)
    else:
        message_text = t(locale, "err_unhandled")

    try:
        msg = update.effective_message
        if msg:
            await msg.reply_text(message_text)
            return
        cq = update.callback_query
        if cq and isinstance(cq.message, Message):
            await cq.message.reply_text(message_text)
            return
        iq = update.inline_query
        if iq:
            desc = message_text if len(message_text) <= 120 else f"{message_text[:117]}..."
            await answer_inline_query_safe(
                iq,
                [
                    InlineQueryResultArticle(
                        id=str(uuid.uuid4()),
                        title=t(locale, "err_inline_article_title"),
                        description=desc,
                        input_message_content=InputTextMessageContent(
                            message_text=message_text
                        ),
                    )
                ],
                cache_time=0,
                is_personal=True,
            )
    except TelegramError:
        logger.debug("Не удалось уведомить пользователя об ошибке", exc_info=True)
