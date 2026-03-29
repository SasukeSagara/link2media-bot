"""Источник: произвольный HTTP(S) URL, если yt-dlp умеет (Instagram, YouTube Shorts и т.д.)."""

from __future__ import annotations

import re
from pathlib import Path

from app.meta import VideoMeta
from app.ytdlp_download import download_media

# Первая похожая на URL подстрока; TikTok обрабатывается источником с большим priority
_URL_RE = re.compile(r"(https?://[^\s]+)", re.IGNORECASE)


class GenericYtDlpSource:
    name = "generic_ytdlp"
    priority = 10

    def find_url_in_text(self, text: str) -> str | None:
        m = _URL_RE.search(text or "")
        if not m:
            return None
        return m.group(1).rstrip(").,]")

    def download(self, url: str, *, inline: bool) -> tuple[Path | None, VideoMeta]:
        return download_media(url, inline=inline)
