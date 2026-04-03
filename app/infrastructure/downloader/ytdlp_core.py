"""Ядро yt-dlp: extract → playlist / только изображения / одно видео (без TikTok-веток)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.domain.download_result import DownloadResult
from app.domain.policies import formats_have_video
from app.domain.video_meta import VideoMeta
from app.infrastructure.downloader.ytdlp_client import (
    download_image_formats,
    download_playlist_files,
    download_single_video_file,
    extract_info,
)

logger = logging.getLogger(__name__)


def download_ytdlp_core(
    ytdlp_url: str,
    out_dir: Path,
    *,
    inline: bool,
    page_html: str | None,
    build_meta: Callable[[dict[str, Any], str | None], VideoMeta],
) -> DownloadResult:
    """
    Скачивание по URL, уже пригодному для yt-dlp.
    build_meta(info, page_html) — сборка VideoMeta (plain build_video_meta или TikTok HTML merge).
    """
    meta_fb = VideoMeta.fallback()
    try:
        info = extract_info(ytdlp_url)
    except Exception:
        logger.exception("yt-dlp: extract_info не удался")
        return DownloadResult.video(None, meta_fb)

    if not info:
        return DownloadResult.video(None, meta_fb)

    meta = build_meta(info, page_html)

    if info.get("_type") == "playlist" and info.get("entries"):
        entries = [e for e in (info.get("entries") or []) if e]
        if len(entries) >= 1:
            paths = download_playlist_files(ytdlp_url, out_dir, inline=inline)
            paths = [p for p in paths if p.exists()]
            if paths:
                return DownloadResult.gallery(paths, meta)

    formats = info.get("formats") or []
    if formats and not formats_have_video(formats):
        img_paths = download_image_formats(info, out_dir)
        img_paths = [p for p in img_paths if p.exists()]
        if img_paths:
            return DownloadResult.gallery(img_paths, meta)

    path, _ = download_single_video_file(ytdlp_url, out_dir, inline=inline)
    return DownloadResult.video(path, meta)
