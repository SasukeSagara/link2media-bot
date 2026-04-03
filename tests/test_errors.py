from app.application.errors import (
    ExtractionError,
    NetworkError,
    QueueOverloadedError,
    SourceUnsupportedError,
)
from app.presentation.telegram.i18n import map_download_error_to_message


def test_error_mapping_ru_queue_overload() -> None:
    msg = map_download_error_to_message(QueueOverloadedError(), "ru")
    assert "перегружен" in msg.lower()


def test_error_mapping_ru_extraction() -> None:
    msg = map_download_error_to_message(ExtractionError(), "ru")
    assert "скачать" in msg.lower() or "видео" in msg.lower()


def test_error_mapping_en_network() -> None:
    msg = map_download_error_to_message(NetworkError(), "en")
    assert "network" in msg.lower()


def test_error_mapping_en_unsupported() -> None:
    msg = map_download_error_to_message(SourceUnsupportedError(), "en")
    assert "support" in msg.lower() or "unavailable" in msg.lower()
