"""Источник: ссылки TikTok."""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path

from app.config import get_settings
from app.domain.download_result import DownloadResult
from app.infrastructure.downloader.tiktok_fallback import (
    build_video_meta_with_tiktok_page_html,
    download_tiktok_photo_page,
    fetch_tiktok_page_html,
    is_tiktok_page_url,
    is_tiktok_photo_url,
    normalize_input_url,
    tiktok_photo_url_to_video_url,
)
from app.infrastructure.downloader.ytdlp_core import download_ytdlp_core

logger = logging.getLogger(__name__)

_TIKTOK_RE = re.compile(
    r"(https?://(?:www\.|vm\.|vt\.|m\.)?(?:tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com)/[^\s]+)",
    re.IGNORECASE,
)


class TikTokSource:
    name = "tiktok"
    priority = 100

    def find_url_in_text(self, text: str) -> str | None:
        m = _TIKTOK_RE.search(text or "")
        return m.group(1).rstrip(").,]") if m else None

    def download(self, url: str, *, inline: bool) -> DownloadResult:
        out_dir = Path(tempfile.mkdtemp(prefix=get_settings().temp_dir_prefix))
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

        page_html: str | None = None
        if is_tiktok_page_url(ytdlp_url):
            page_html = fetch_tiktok_page_html(ytdlp_url)

        return download_ytdlp_core(
            ytdlp_url,
            out_dir,
            inline=inline,
            page_html=page_html,
            build_meta=build_video_meta_with_tiktok_page_html,
        )
