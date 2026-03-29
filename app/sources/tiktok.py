"""Источник: ссылки TikTok."""

from __future__ import annotations

import re
from pathlib import Path

from app.meta import VideoMeta
from app.ytdlp_download import download_media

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

    def download(self, url: str, *, inline: bool) -> tuple[Path | None, VideoMeta]:
        return download_media(url, inline=inline)
