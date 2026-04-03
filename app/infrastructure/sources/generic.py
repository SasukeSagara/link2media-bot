"""Источник: произвольный HTTP(S) URL для yt-dlp."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from app.config import get_settings
from app.domain.download_result import DownloadResult
from app.domain.video_meta import build_video_meta
from app.infrastructure.downloader.url_normalize import normalize_generic_url
from app.infrastructure.downloader.ytdlp_core import download_ytdlp_core

_URL_RE = re.compile(r"(https?://[^\s]+)", re.IGNORECASE)


class GenericYtDlpSource:
    name = "generic_ytdlp"
    priority = 10

    def find_url_in_text(self, text: str) -> str | None:
        m = _URL_RE.search(text or "")
        if not m:
            return None
        return m.group(1).rstrip(").,]")

    def download(self, url: str, *, inline: bool) -> DownloadResult:
        out_dir = Path(tempfile.mkdtemp(prefix=get_settings().temp_dir_prefix))
        normalized = normalize_generic_url(url)
        return download_ytdlp_core(
            normalized,
            out_dir,
            inline=inline,
            page_html=None,
            build_meta=lambda info, _: build_video_meta(info),
        )
