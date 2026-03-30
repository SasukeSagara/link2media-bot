"""Источник: ссылки TikTok."""

from __future__ import annotations

import re

from app.domain.download_result import DownloadResult
from app.infrastructure.downloader.unified import download_unified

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
        return download_unified(url, inline=inline)
