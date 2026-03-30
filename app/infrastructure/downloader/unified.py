"""Единый сценарий скачивания (видео/галерея) поверх downloader-адаптеров."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from app.config import get_settings
from app.domain.download_result import DownloadResult
from app.domain.policies import formats_have_video
from app.domain.video_meta import VideoMeta
from app.infrastructure.downloader.tiktok_fallback import (
    build_video_meta_with_tiktok_page_html,
    download_tiktok_photo_page,
    fetch_tiktok_page_html,
    is_tiktok_page_url,
    is_tiktok_photo_url,
    normalize_input_url,
    tiktok_photo_url_to_video_url,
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
        logger.warning(
            "TikTok photo HTML-fallback не дал файлов, пробуем yt-dlp и остальную логику"
        )

    ytdlp_url = (
        tiktok_photo_url_to_video_url(normalized_url)
        if is_tt_photo
        else normalized_url
    )

    try:
        info = extract_info(ytdlp_url)
    except Exception:
        logger.exception("yt-dlp: extract_info не удался")
        return DownloadResult.video(None, meta_fb)

    if not info:
        return DownloadResult.video(None, meta_fb)

    page_html: str | None = None
    if is_tiktok_page_url(ytdlp_url):
        page_html = fetch_tiktok_page_html(ytdlp_url)
    meta = build_video_meta_with_tiktok_page_html(info, page_html)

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
