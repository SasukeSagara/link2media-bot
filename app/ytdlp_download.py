"""Скачивание медиа через yt-dlp."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Any

import yt_dlp

from app.meta import VideoMeta, build_video_meta

logger = logging.getLogger(__name__)

YDL_OPTS_BASE: dict[str, Any] = {
    "quiet": True,
    "no_warnings": True,
    "extract_flat": False,
    "nocheckcertificate": True,
    "socket_timeout": 30,
}

YDL_DOWNLOAD: dict[str, Any] = {
    **YDL_OPTS_BASE,
    "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
    "merge_output_format": "mp4",
}

YDL_DOWNLOAD_INLINE: dict[str, Any] = {
    **YDL_OPTS_BASE,
    "format": (
        "best[height<=720][ext=mp4]/"
        "best[height<=720]/"
        "best[ext=mp4]/"
        "best"
    ),
    "merge_output_format": "mp4",
}


def download_media(
    url: str,
    *,
    inline: bool = False,
) -> tuple[Path | None, VideoMeta]:
    """
    Скачивает видео во временный файл. Подходит для любого сайта, который поддерживает yt-dlp.
    """
    out_dir = Path(tempfile.gettempdir())
    out_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(out_dir / "dl_%(id)s.%(ext)s")
    base = YDL_DOWNLOAD_INLINE if inline else YDL_DOWNLOAD
    opts = {**base, "outtmpl": out_tmpl}
    meta = VideoMeta.fallback()
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                return None, meta
            meta = build_video_meta(info)
            p = Path(ydl.prepare_filename(info))
            if p.exists():
                return p, meta
            rid = info.get("id") or ""
            for ext in ("mp4", "webm", "mkv"):
                cand = out_dir / f"dl_{rid}.{ext}"
                if cand.exists():
                    return cand, meta
    except Exception:
        logger.exception("yt-dlp download failed")
        return None, VideoMeta.fallback()
    return None, meta
