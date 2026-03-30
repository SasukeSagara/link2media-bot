from app.application.errors import (
    ExtractionError,
    NetworkError,
    QueueOverloadedError,
    SourceUnsupportedError,
    map_download_error_to_message,
)


def test_error_mapping_for_queue_overload() -> None:
    msg = map_download_error_to_message(QueueOverloadedError())
    assert "перегружен" in msg


def test_error_mapping_for_extraction() -> None:
    msg = map_download_error_to_message(ExtractionError())
    assert "Не удалось скачать видео" in msg


def test_error_mapping_for_network() -> None:
    msg = map_download_error_to_message(NetworkError())
    assert "Сетевая ошибка" in msg


def test_error_mapping_for_unsupported() -> None:
    msg = map_download_error_to_message(SourceUnsupportedError())
    assert "не поддерживается" in msg
