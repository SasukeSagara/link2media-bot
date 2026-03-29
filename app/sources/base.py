"""Абстракция источника видео."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.meta import VideoMeta


class MediaSource(Protocol):
    name: str
    priority: int

    def find_url_in_text(self, text: str) -> str | None:
        """Возвращает URL из текста или None."""
        ...

    def download(self, url: str, *, inline: bool) -> tuple[Path | None, VideoMeta]:
        ...
