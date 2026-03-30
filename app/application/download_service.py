"""Application-сервис скачивания и подготовки результатов."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from app.application.errors import (
    DownloadTimeoutError,
    ExtractionError,
    FileTooLargeError,
    QueueOverloadedError,
    QueueStoppedError,
)
from app.download_result import DownloadResult
from app.queue import DownloadQueue
from app.sources.base import MediaSource
from app.ytdlp_download import MAX_PHOTO_BYTES, MAX_VIDEO_BYTES

logger = logging.getLogger(__name__)

_VIDEO_SUFFIX = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


@dataclass(frozen=True)
class PreparedMessageResult:
    kind: str
    caption: str | None
    video_path: Path | None = None
    gallery_paths: tuple[Path, ...] = ()


class DownloadService:
    """Координирует скачивание и post-processing без Telegram transport-логики."""

    def __init__(self, queue: DownloadQueue) -> None:
        self._queue = queue

    async def download(self, source: MediaSource, url: str, *, inline: bool) -> DownloadResult:
        try:
            return await self._queue.submit(partial(source.download, url, inline=inline))
        except asyncio.TimeoutError as e:
            raise DownloadTimeoutError() from e
        except OverflowError as e:
            raise QueueOverloadedError() from e
        except RuntimeError as e:
            text = str(e).lower()
            if "stopped" in text:
                raise QueueStoppedError() from e
            raise ExtractionError() from e
        except Exception as e:
            logger.exception("download service: extraction failed")
            raise ExtractionError() from e

    async def download_with_timeout(
        self,
        source: MediaSource,
        url: str,
        *,
        inline: bool,
        timeout_sec: float,
    ) -> DownloadResult:
        try:
            return await asyncio.wait_for(
                self.download(source, url, inline=inline),
                timeout=timeout_sec,
            )
        except asyncio.TimeoutError as e:
            raise DownloadTimeoutError() from e

    def prepare_message_result(
        self,
        result: DownloadResult,
        *,
        send_original_caption: bool,
    ) -> PreparedMessageResult:
        cap = result.meta.caption if send_original_caption else None
        if result.kind == "gallery":
            paths = self._filter_gallery_paths(list(result.gallery_paths))
            return PreparedMessageResult(
                kind="gallery",
                caption=cap,
                gallery_paths=tuple(paths),
            )
        return PreparedMessageResult(
            kind="video",
            caption=cap,
            video_path=result.video_path,
        )

    def validate_video_size(self, path: Path) -> None:
        if path.stat().st_size > MAX_VIDEO_BYTES:
            raise FileTooLargeError()

    def cleanup_result(self, result: DownloadResult) -> None:
        if result.kind == "gallery":
            self._unlink_paths(result.gallery_paths)
            return
        if result.video_path:
            self._unlink_paths((result.video_path,))

    @staticmethod
    def _is_video_file(path: Path) -> bool:
        return path.suffix.lower() in _VIDEO_SUFFIX

    def _filter_gallery_paths(self, paths: list[Path]) -> list[Path]:
        good: list[Path] = []
        for p in paths:
            if not p.is_file():
                continue
            sz = p.stat().st_size
            if self._is_video_file(p):
                if sz <= MAX_VIDEO_BYTES:
                    good.append(p)
            else:
                if sz <= MAX_PHOTO_BYTES:
                    good.append(p)
        return good

    @staticmethod
    def _unlink_paths(paths: tuple[Path, ...] | list[Path]) -> None:
        parents: set[Path] = set()
        for p in paths:
            try:
                parents.add(p.parent)
                p.unlink(missing_ok=True)
            except OSError:
                pass
        for d in parents:
            if d.name.startswith("ttd_job_"):
                try:
                    d.rmdir()
                except OSError:
                    pass
