"""Абстракция источника медиа."""

from __future__ import annotations

from typing import Protocol

from app.domain.download_result import DownloadResult


class MediaSource(Protocol):
    name: str
    priority: int

    def find_url_in_text(self, text: str) -> str | None:
        ...

    def download(self, url: str, *, inline: bool) -> DownloadResult:
        ...
