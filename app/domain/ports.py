"""Domain ports (hexagonal-lite)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.domain.download_result import DownloadResult
from app.domain.user_preferences import UserPreferences


class DownloaderPort(Protocol):
    def download(self, url: str, *, inline: bool) -> DownloadResult:
        ...


class StoragePort(Protocol):
    def cleanup_paths(self, paths: tuple[Path, ...] | list[Path]) -> None:
        ...


class MessageGatewayPort(Protocol):
    async def send_text(self, text: str) -> None:
        ...


class UserPreferencesRepository(Protocol):
    def get(self, user_id: int) -> UserPreferences:
        ...

    def upsert(self, prefs: UserPreferences) -> None:
        ...

    def delete(self, user_id: int) -> None:
        ...
