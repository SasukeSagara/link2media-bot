"""Порты домена (hexagonal-lite)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.domain.download_result import DownloadResult


class DownloaderPort(Protocol):
    def download(self, url: str, *, inline: bool) -> DownloadResult:
        ...


class StoragePort(Protocol):
    def cleanup_paths(self, paths: tuple[Path, ...] | list[Path]) -> None:
        ...


class MessageGatewayPort(Protocol):
    async def send_text(self, text: str) -> None:
        ...
