"""Application service for downloading and preparing results."""

from __future__ import annotations

import asyncio
import logging
import urllib.error
import uuid
from dataclasses import dataclass
from pathlib import Path

from yt_dlp.utils import DownloadError as YtDlpDownloadError

from app.application.context import set_current_job_id
from app.application.errors import (
    CircuitOpenError,
    DownloadTimeoutError,
    ExtractionError,
    FileTooLargeError,
    NetworkError,
    QueueOverloadedError,
    QueueStoppedError,
    SourceUnsupportedError,
    UserPendingLimitError,
)
from app.infrastructure.downloader.ytdlp_client import YtDlpCircuitOpenError
from app.infrastructure.queue.exceptions import UserPendingLimitExceeded
from app.config import get_settings
from app.domain.download_result import DownloadResult
from app.infrastructure.queue import DownloadQueue
from app.infrastructure.sources.base import MediaSource

logger = logging.getLogger(__name__)

_VIDEO_SUFFIX = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}


@dataclass(frozen=True)
class PreparedMessageResult:
    kind: str
    caption: str | None
    video_path: Path | None = None
    gallery_paths: tuple[Path, ...] = ()


class DownloadService:
    """Coordinates download and post-processing without Telegram transport logic."""

    def __init__(self, queue: DownloadQueue) -> None:
        self._queue = queue

    @staticmethod
    def _classify_download_exception(exc: Exception) -> Exception:
        if isinstance(exc, YtDlpCircuitOpenError):
            return CircuitOpenError()
        if isinstance(exc, (urllib.error.URLError, TimeoutError, OSError)):
            return NetworkError()
        if isinstance(exc, YtDlpDownloadError):
            text = str(exc).lower()
            if "unsupported url" in text or "unsupported" in text:
                return SourceUnsupportedError()
            if "timed out" in text or "network" in text:
                return NetworkError()
            return ExtractionError()
        return ExtractionError()

    async def download(
        self,
        source: MediaSource,
        url: str,
        *,
        inline: bool,
        user_id: int | None = None,
    ) -> DownloadResult:
        job_id = uuid.uuid4().hex[:12]

        def _job() -> DownloadResult:
            set_current_job_id(job_id)
            try:
                return source.download(url, inline=inline)
            finally:
                set_current_job_id(None)

        try:
            logger.info("download start source=%s inline=%s job=%s", source.name, inline, job_id)
            result = await self._queue.submit(_job, job_id=job_id, user_id=user_id)
            logger.info("download done source=%s kind=%s job=%s", source.name, result.kind, job_id)
            return result
        except asyncio.TimeoutError as e:
            raise DownloadTimeoutError() from e
        except UserPendingLimitExceeded as e:
            raise UserPendingLimitError() from e
        except OverflowError as e:
            raise QueueOverloadedError() from e
        except RuntimeError as e:
            text = str(e).lower()
            if "stopped" in text:
                raise QueueStoppedError() from e
            raise ExtractionError() from e
        except Exception as e:
            mapped = self._classify_download_exception(e)
            logger.exception("download service: failed job=%s reason=%s", job_id, type(mapped).__name__)
            raise mapped from e

    async def download_with_timeout(
        self,
        source: MediaSource,
        url: str,
        *,
        inline: bool,
        timeout_sec: float,
        user_id: int | None = None,
    ) -> DownloadResult:
        try:
            return await asyncio.wait_for(
                self.download(source, url, inline=inline, user_id=user_id),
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
        if path.stat().st_size > get_settings().max_video_bytes:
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
                if sz <= get_settings().max_video_bytes:
                    good.append(p)
            else:
                if sz <= get_settings().max_photo_bytes:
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
            if d.name.startswith(get_settings().temp_dir_prefix):
                try:
                    d.rmdir()
                except OSError:
                    pass
