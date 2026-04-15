from app.application.errors import (
    ExtractionError,
    NetworkError,
    QueueOverloadedError,
    SourceUnsupportedError,
)
from app.presentation.i18n import map_download_error_to_message


def test_error_mapping_en_queue_overload() -> None:
    msg = map_download_error_to_message(QueueOverloadedError(), "en")
    assert "busy" in msg.lower() or "try again" in msg.lower()


def test_error_mapping_en_extraction() -> None:
    msg = map_download_error_to_message(ExtractionError(), "en")
    assert "download" in msg.lower() or "video" in msg.lower()


def test_error_mapping_en_network() -> None:
    msg = map_download_error_to_message(NetworkError(), "en")
    assert "network" in msg.lower()


def test_error_mapping_en_unsupported() -> None:
    msg = map_download_error_to_message(SourceUnsupportedError(), "en")
    assert "support" in msg.lower() or "unavailable" in msg.lower()
