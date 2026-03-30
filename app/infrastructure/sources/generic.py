"""Источник: произвольный HTTP(S) URL для yt-dlp."""

from __future__ import annotations

import re

from app.domain.download_result import DownloadResult
from app.infrastructure.downloader.unified import download_unified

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
        return download_unified(url, inline=inline)
