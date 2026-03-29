"""Извлечение и загрузка видео TikTok через yt-dlp."""

from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp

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

# yt-dlp часто подставляет такой «технический» title
_GENERIC_TIKTOK_TITLE = re.compile(r"^TikTok\s+video\s+#\d+\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class VideoMeta:
    """Человекочитаемые поля для inline и подписи к видео в ЛС."""

    title: str
    description: str | None = None
    caption: str | None = None

    @staticmethod
    def fallback() -> VideoMeta:
        return VideoMeta(title="TikTok", description=None, caption=None)


def _truncate(s: str, max_len: int) -> str:
    s = s.strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip() + "…"


def _format_duration(seconds: Any) -> str | None:
    if seconds is None:
        return None
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return None
    if s < 0:
        return None
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m}:{sec:02d}"


def _is_generic_tiktok_title(title: str) -> bool:
    t = title.strip()
    if not t:
        return True
    return bool(_GENERIC_TIKTOK_TITLE.match(t))


def build_video_meta(info: dict[str, Any]) -> VideoMeta:
    """
    Собирает заголовок и подзаголовок для inline и подпись для отправки в чат.
    Опирается на поля yt-dlp: description, title, uploader, duration, track, artist.
    """
    uploader = (info.get("uploader") or info.get("creator") or "").strip()
    desc = (info.get("description") or "").strip()
    title_raw = (info.get("title") or "").strip()
    duration = info.get("duration")
    track = (info.get("track") or "").strip()
    artist = (info.get("artist") or "").strip()

    first_line = desc.split("\n", 1)[0].strip() if desc else ""

    # Заголовок в списке inline: сначала первая строка подписи к ролику
    if first_line and not first_line.startswith("http"):
        title = _truncate(first_line, 120)
    elif title_raw and not _is_generic_tiktok_title(title_raw):
        title = _truncate(title_raw, 120)
    elif uploader:
        title = _truncate(
            uploader if uploader.startswith("@") else f"@{uploader}",
            120,
        )
    elif title_raw:
        title = _truncate(title_raw, 120)
    else:
        title = "TikTok"

    # Подзаголовок (description в InlineQueryResultCachedVideo)
    parts: list[str] = []
    dur = _format_duration(duration)
    if dur:
        parts.append(dur)

    display_u = ""
    if uploader:
        display_u = uploader if uploader.startswith("@") else f"@{uploader}"
        # Не дублируем автора, если он уже в заголовке
        if display_u not in title and uploader.replace("@", "") not in title:
            parts.append(display_u)

    music = " — ".join(x for x in (artist, track) if x)
    if music:
        parts.append(_truncate(music, 100))

    if desc and "\n" in desc:
        rest = desc.split("\n", 1)[1].strip()
        if rest and rest not in title:
            parts.append(_truncate(rest, 120))

    description: str | None = " · ".join(parts) if parts else None
    if description and len(description) > 512:
        description = description[:509] + "..."

    # Подпись к видео в ЛС: полная подпись с TikTok (до лимита Telegram)
    caption: str | None = None
    if desc:
        caption = desc[:1024]
    elif uploader and title_raw and not _is_generic_tiktok_title(title_raw):
        caption = f"{uploader}\n{title_raw}"[:1024]
    elif uploader:
        caption = uploader[:1024]

    return VideoMeta(title=title or "TikTok", description=description, caption=caption)


def download_to_file(
    url: str,
    out_dir: Path | None = None,
    *,
    inline: bool = False,
) -> tuple[Path | None, VideoMeta]:
    """
    Скачивает видео во временный файл.
    Возвращает (путь или None, метаданные для подписей).
    """
    out_dir = out_dir or Path(tempfile.gettempdir())
    out_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(out_dir / "tt_%(id)s.%(ext)s")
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
                cand = out_dir / f"tt_{rid}.{ext}"
                if cand.exists():
                    return cand, meta
    except Exception:
        logger.exception("download failed")
        return None, VideoMeta.fallback()
    return None, meta
