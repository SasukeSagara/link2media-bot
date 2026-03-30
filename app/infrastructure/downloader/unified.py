"""Единый сценарий скачивания (видео/галерея) поверх downloader-адаптеров."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from app.config import get_settings
from app.domain.download_result import DownloadResult
from app.domain.policies import formats_have_video
from app.domain.video_meta import VideoMeta, build_video_meta
from app.infrastructure.downloader.tiktok_fallback import (
    download_tiktok_photo_page,
    is_tiktok_photo_url,
    normalize_input_url,
)
from app.infrastructure.downloader.ytdlp_client import (
    download_image_formats,
    download_playlist_files,
    download_single_video_file,
    extract_info,
)

logger = logging.getLogger(__name__)


def download_unified(url: str, *, inline: bool = False) -> DownloadResult:
    out_dir = Path(tempfile.mkdtemp(prefix=get_settings().temp_dir_prefix))
    meta_fb = VideoMeta.fallback()
    normalized_url = normalize_input_url(url)
    is_tt_photo = is_tiktok_photo_url(normalized_url)

    if is_tt_photo:
        logger.warning("TikTok photo precheck: url=%s", normalized_url)
        paths, meta = download_tiktok_photo_page(normalized_url, out_dir)
        paths = [p for p in paths if p.exists()]
        if paths:
            return DownloadResult.gallery(paths, meta)
        logger.warning("TikTok photo fallback не дал файлов, прекращаем без video-fallback")
        return DownloadResult.video(None, meta_fb)

    try:
        info = extract_info(normalized_url)
    except Exception:
        if is_tt_photo:
            paths, meta = download_tiktok_photo_page(normalized_url, out_dir)
            paths = [p for p in paths if p.exists()]
            if paths:
                return DownloadResult.gallery(paths, meta)
        logger.exception("yt-dlp: extract_info не удался")
        return DownloadResult.video(None, meta_fb)

    if not info:
        return DownloadResult.video(None, meta_fb)
    meta = build_video_meta(info)

    if info.get("_type") == "playlist" and info.get("entries"):
        entries = [e for e in (info.get("entries") or []) if e]
        if len(entries) >= 1:
            paths = download_playlist_files(normalized_url, out_dir, inline=inline)
            paths = [p for p in paths if p.exists()]
            if paths:
                return DownloadResult.gallery(paths, meta)

    formats = info.get("formats") or []
    if formats and not formats_have_video(formats):
        img_paths = download_image_formats(info, out_dir)
        img_paths = [p for p in img_paths if p.exists()]
        if img_paths:
            return DownloadResult.gallery(img_paths, meta)

    path, meta_v = download_single_video_file(normalized_url, out_dir, inline=inline)
    return DownloadResult.video(path, meta_v)
