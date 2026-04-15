"""Tests for global error handler (update paths and locale without prefs)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram import CallbackQuery, Chat, InlineQuery, Message, Update, User

from app.application.errors import NetworkError, QueueOverloadedError
from app.application.user_preferences_service import UserPreferencesService
from app.config import get_settings
from app.presentation.i18n import map_download_error_to_message, t
from app.presentation.telegram.handlers.error_handling import on_application_error


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "test-token-for-error-handling")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def message_reply_mock(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock()

    async def fake_reply_text(self: Message, text: str, **kwargs: object) -> Message:
        await mock(text, **kwargs)
        return self

    monkeypatch.setattr(Message, "reply_text", fake_reply_text)
    return mock


@pytest.fixture
def inline_answer_mock(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock()

    async def fake_answer(
        self: InlineQuery,
        results: object,
        **kwargs: object,
    ) -> bool | None:
        return await mock(results, **kwargs)

    monkeypatch.setattr(InlineQuery, "answer", fake_answer)
    return mock


def _user(uid: int = 1, *, lang: str | None = "en") -> User:
    return User(id=uid, first_name="T", is_bot=False, language_code=lang)


def _private_chat() -> Chat:
    return Chat(id=10, type=Chat.PRIVATE)


def _message(*, user: User | None) -> Message:
    return Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=_private_chat(),
        from_user=user,
    )


@pytest.mark.asyncio
async def test_error_handler_uses_telegram_locale_when_prefs_missing(
    message_reply_mock: AsyncMock,
) -> None:
    user = _user(42, lang="ru")
    msg = _message(user=user)
    update = Update(update_id=1, message=msg)

    context = MagicMock()
    context.error = RuntimeError("boom")
    context.bot_data = {}

    await on_application_error(update, context)

    message_reply_mock.assert_awaited_once()
    assert message_reply_mock.call_args[0][0] == t("ru", "err_unhandled")


@pytest.mark.asyncio
async def test_error_handler_en_when_no_user(message_reply_mock: AsyncMock) -> None:
    msg = _message(user=None)
    update = Update(update_id=1, message=msg)

    context = MagicMock()
    context.error = RuntimeError("x")
    context.bot_data = {}

    await on_application_error(update, context)

    message_reply_mock.assert_awaited_once_with(t("en", "err_unhandled"))


@pytest.mark.asyncio
async def test_error_handler_download_error_maps_message(
    message_reply_mock: AsyncMock,
) -> None:
    user = _user(1, lang="en")
    msg = _message(user=user)
    update = Update(update_id=1, message=msg)

    context = MagicMock()
    context.error = QueueOverloadedError()
    context.bot_data = {}

    await on_application_error(update, context)

    expected = map_download_error_to_message(QueueOverloadedError(), "en")
    message_reply_mock.assert_awaited_once_with(expected)


@pytest.mark.asyncio
async def test_error_handler_prefs_service_resolves_locale(
    message_reply_mock: AsyncMock,
) -> None:
    user = _user(99, lang="en")
    msg = _message(user=user)
    update = Update(update_id=1, message=msg)

    prefs = MagicMock(spec=UserPreferencesService)
    prefs.resolve_locale.return_value = "ru"

    context = MagicMock()
    context.error = NetworkError()
    context.bot_data = {"user_preferences_service": prefs}

    await on_application_error(update, context)

    prefs.resolve_locale.assert_called_once_with(99, "en")
    expected = map_download_error_to_message(NetworkError(), "ru")
    message_reply_mock.assert_awaited_once_with(expected)


@pytest.mark.asyncio
async def test_error_handler_callback_query_replies_on_message(
    message_reply_mock: AsyncMock,
) -> None:
    user = _user(1, lang="de")
    cq_msg = _message(user=user)
    cq = CallbackQuery(
        id="cq",
        from_user=user,
        chat_instance="ci",
        message=cq_msg,
    )
    update = Update(update_id=2, callback_query=cq)

    context = MagicMock()
    context.error = RuntimeError("x")
    context.bot_data = {}

    await on_application_error(update, context)

    message_reply_mock.assert_awaited_once_with(t("en", "err_unhandled"))


@pytest.mark.asyncio
async def test_error_handler_inline_query_answers_article(
    inline_answer_mock: AsyncMock,
) -> None:
    user = _user(1, lang="ru")
    iq = InlineQuery(id="iq", from_user=user, query="q", offset="")
    update = Update(update_id=3, inline_query=iq)

    context = MagicMock()
    context.error = RuntimeError("boom")
    context.bot_data = {}

    await on_application_error(update, context)

    inline_answer_mock.assert_awaited_once()
    args, kwargs = inline_answer_mock.call_args
    assert kwargs.get("cache_time") == 0
    assert kwargs.get("is_personal") is True
    results = args[0]
    assert len(results) == 1
    imc = results[0].input_message_content
    assert imc.message_text == t("ru", "err_unhandled")
