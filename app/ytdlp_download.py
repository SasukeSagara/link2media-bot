"""Скачивание медиа через yt-dlp: видео, плейлист или набор изображений."""

from __future__ import annotations

import logging
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yt_dlp

from app.download_result import DownloadResult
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

# Лимиты Telegram Bot API (ориентиры)
MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_PHOTO_BYTES = 10 * 1024 * 1024


def _formats_have_video(formats: list[dict[str, Any]]) -> bool:
    for f in formats:
        vc = f.get("vcodec")
        if vc and str(vc).lower() not in ("none", "null"):
            return True
    return False


def _collect_image_only_formats(info: dict[str, Any]) -> list[dict[str, Any]]:
    """Форматы, похожие на отдельные картинки (без видеокодека)."""
    formats = info.get("formats") or []
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for f in formats:
        ext = (f.get("ext") or "").lower()
        if ext not in ("jpg", "jpeg", "png", "webp"):
            continue
        vc = f.get("vcodec")
        if vc and str(vc).lower() not in ("none", "null"):
            continue
        u = f.get("url")
        if not u or u in seen_urls:
            continue
        seen_urls.add(u)
        out.append(f)
    return out


def _http_download_file(url: str, dest: Path, headers: dict[str, str]) -> None:
    h = {k: v for k, v in headers.items() if v}
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=60) as resp:
        dest.write_bytes(resp.read())


def _download_image_formats(
    info: dict[str, Any],
    out_dir: Path,
) -> list[Path]:
    fmt_list = _collect_image_only_formats(info)
    if not fmt_list:
        return []
    headers: dict[str, str] = {}
    for h in (info.get("http_headers"), info.get("client_headers")):
        if isinstance(h, dict):
            headers.update({str(k): str(v) for k, v in h.items() if v is not None})
    paths: list[Path] = []
    vid = str(info.get("id") or "img")
    for i, fmt in enumerate(fmt_list):
        url = fmt.get("url")
        if not url:
            continue
        ext = (fmt.get("ext") or "jpg").lower()
        if ext == "jpeg":
            ext = "jpg"
        dest = out_dir / f"img_{vid}_{i}.{ext}"
        try:
            _http_download_file(url, dest, headers)
            paths.append(dest)
        except (urllib.error.URLError, OSError, TimeoutError):
            logger.exception("скачивание кадра %s не удалось", i)
    return paths


def _finished_hook(finished: list[str]) -> Any:
    def hook(d: dict[str, Any]) -> None:
        if d.get("status") == "finished":
            fn = d.get("filename")
            if fn:
                finished.append(fn)

    return hook


def _download_playlist_files(
    url: str,
    out_dir: Path,
    *,
    inline: bool,
) -> list[Path]:
    """Скачивает все элементы плейлиста (карусель, альбом и т.д.)."""
    fmt = (
        "best[height<=720][ext=mp4]/best[height<=720]/best[ext=mp4]/best"
        if inline
        else "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
    )
    finished: list[str] = []
    opts: dict[str, Any] = {
        **YDL_OPTS_BASE,
        "format": fmt,
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / "pl_%(playlist_index)s_%(id)s.%(ext)s"),
        "progress_hooks": [_finished_hook(finished)],
        "noplaylist": False,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            full = ydl.extract_info(url, download=True)
    except Exception:
        logger.exception("скачивание плейлиста не удалось")
        return []
    paths = [Path(p) for p in finished if Path(p).exists()]
    if not paths and full:
        for e in full.get("entries") or []:
            if not isinstance(e, dict):
                continue
            fp = e.get("filepath")
            if fp and Path(fp).exists():
                paths.append(Path(fp))
    return paths


def _download_single_video_file(
    url: str,
    out_dir: Path,
    *,
    inline: bool,
) -> tuple[Path | None, VideoMeta]:
    out_tmpl = str(out_dir / "dl_%(id)s.%(ext)s")
    base = YDL_DOWNLOAD_INLINE if inline else YDL_DOWNLOAD
    opts = {**base, "outtmpl": out_tmpl}
    meta = VideoMeta.fallback()
    finished: list[str] = []
    opts["progress_hooks"] = [_finished_hook(finished)]
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                return None, meta
            meta = build_video_meta(info)
            if finished:
                p = Path(finished[-1])
                if p.exists():
                    return p, meta
            p = Path(ydl.prepare_filename(info))
            if p.exists():
                return p, meta
            rid = info.get("id") or ""
            for ext in ("mp4", "webm", "mkv"):
                cand = out_dir / f"dl_{rid}.{ext}"
                if cand.exists():
                    return cand, meta
    except Exception:
        logger.exception("yt-dlp: скачивание видео не удалось")
        return None, VideoMeta.fallback()
    return None, meta


def download_unified(url: str, *, inline: bool = False) -> DownloadResult:
    """
    Пробует понять тип контента и скачать:
    - плейлист / несколько файлов → gallery;
    - только image-форматы в metadata → gallery;
    - иначе одно видео.
    """
    out_dir = Path(tempfile.gettempdir())
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_fb = VideoMeta.fallback()

    try:
        with yt_dlp.YoutubeDL({**YDL_OPTS_BASE}) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        logger.exception("yt-dlp: extract_info не удался")
        return DownloadResult.video(None, meta_fb)

    if not info:
        return DownloadResult.video(None, meta_fb)

    meta = build_video_meta(info)

    # Плейлист (несколько элементов)
    if info.get("_type") == "playlist" and info.get("entries"):
        entries = [e for e in (info.get("entries") or []) if e]
        if len(entries) >= 1:
            paths = _download_playlist_files(url, out_dir, inline=inline)
            paths = [p for p in paths if p.exists()]
            if paths:
                return DownloadResult.gallery(paths, meta)

    # Набор картинок в formats (без видеопотока)
    formats = info.get("formats") or []
    if formats and not _formats_have_video(formats):
        img_paths = _download_image_formats(info, out_dir)
        img_paths = [p for p in img_paths if p.exists()]
        if img_paths:
            return DownloadResult.gallery(img_paths, meta)

    # Обычное видео
    path, meta_v = _download_single_video_file(url, out_dir, inline=inline)
    return DownloadResult.video(path, meta_v)
