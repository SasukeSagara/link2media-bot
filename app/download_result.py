"""Результат загрузки: одно видео или набор файлов (альбом)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.meta import VideoMeta


@dataclass(frozen=True)
class DownloadResult:
    kind: Literal["video", "gallery"]
    meta: VideoMeta
    video_path: Path | None = None
    gallery_paths: tuple[Path, ...] = ()

    @staticmethod
    def video(path: Path | None, meta: VideoMeta) -> DownloadResult:
        return DownloadResult(kind="video", meta=meta, video_path=path)

    @staticmethod
    def gallery(paths: list[Path], meta: VideoMeta) -> DownloadResult:
        return DownloadResult(
            kind="gallery",
            meta=meta,
            gallery_paths=tuple(paths),
        )
