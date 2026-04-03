"""Клиент-обёртка над yt-dlp: extract/download playlist/video/images."""

from __future__ import annotations

import logging
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import DownloadError as YtDlpDownloadError

from app.config import get_settings
from app.domain.policies import collect_image_only_formats
from app.domain.video_meta import VideoMeta, build_video_meta

logger = logging.getLogger(__name__)


class YtDlpCircuitOpenError(Exception):
    """Circuit breaker: слишком много неудачных extract подряд."""


_CIRCUIT_LOCK = threading.Lock()
_CIRCUIT_FAILURE_STREAK = 0
_CIRCUIT_OPEN_UNTIL = 0.0


def _circuit_check() -> None:
    settings = get_settings()
    if settings.circuit_breaker_threshold <= 0:
        return
    now = time.monotonic()
    with _CIRCUIT_LOCK:
        if now < _CIRCUIT_OPEN_UNTIL:
            raise YtDlpCircuitOpenError()


def _circuit_on_success() -> None:
    global _CIRCUIT_FAILURE_STREAK
    with _CIRCUIT_LOCK:
        _CIRCUIT_FAILURE_STREAK = 0


def _circuit_on_extract_failed() -> None:
    global _CIRCUIT_FAILURE_STREAK, _CIRCUIT_OPEN_UNTIL
    settings = get_settings()
    thr = settings.circuit_breaker_threshold
    if thr <= 0:
        return
    with _CIRCUIT_LOCK:
        _CIRCUIT_FAILURE_STREAK += 1
        if _CIRCUIT_FAILURE_STREAK >= thr:
            _CIRCUIT_OPEN_UNTIL = time.monotonic() + settings.circuit_breaker_cooldown_sec
            _CIRCUIT_FAILURE_STREAK = 0
            logger.warning(
                "yt-dlp circuit open for %.0fs after %s failures",
                settings.circuit_breaker_cooldown_sec,
                thr,
            )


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

YDL_DOWNLOAD_NO_FFMPEG: dict[str, Any] = {
    **YDL_OPTS_BASE,
    "format": "best[ext=mp4]/best",
}

YDL_DOWNLOAD_INLINE_NO_FFMPEG: dict[str, Any] = {
    **YDL_OPTS_BASE,
    "format": (
        "best[height<=720][ext=mp4]/"
        "best[height<=720]/"
        "best[ext=mp4]/"
        "best"
    ),
}


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def extract_info(url: str) -> dict[str, Any] | None:
    settings = get_settings()
    _circuit_check()
    last_err: Exception | None = None
    for attempt in range(1, settings.network_retry_attempts + 1):
        try:
            with yt_dlp.YoutubeDL({**YDL_OPTS_BASE}) as ydl:
                info = ydl.extract_info(url, download=False)
                _circuit_on_success()
                return info
        except YtDlpDownloadError as e:
            last_err = e
            text = str(e).lower()
            if (
                "timed out" not in text
                and "network" not in text
                and "incomplete" not in text
                and "error reading response" not in text
            ):
                raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
        if attempt < settings.network_retry_attempts:
            time.sleep(settings.network_retry_base_delay_sec * attempt)
    if last_err:
        _circuit_on_extract_failed()
        raise last_err
    return None


def download_playlist_files(url: str, out_dir: Path, *, inline: bool) -> list[Path]:
    ffmpeg_installed = has_ffmpeg()
    fmt = (
        "best[height<=720][ext=mp4]/best[height<=720]/best[ext=mp4]/best"
        if inline
        else (
            "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
            if ffmpeg_installed
            else "best[ext=mp4]/best"
        )
    )
    finished: list[str] = []
    opts: dict[str, Any] = {
        **YDL_OPTS_BASE,
        "format": fmt,
        "outtmpl": str(out_dir / "pl_%(playlist_index)s_%(id)s.%(ext)s"),
        "progress_hooks": [_finished_hook(finished)],
        "noplaylist": False,
    }
    if ffmpeg_installed:
        opts["merge_output_format"] = "mp4"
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


def download_single_video_file(
    url: str,
    out_dir: Path,
    *,
    inline: bool,
) -> tuple[Path | None, VideoMeta]:
    out_tmpl = str(out_dir / "dl_%(id)s.%(ext)s")
    ffmpeg_installed = has_ffmpeg()
    if inline:
        base = YDL_DOWNLOAD_INLINE if ffmpeg_installed else YDL_DOWNLOAD_INLINE_NO_FFMPEG
    else:
        base = YDL_DOWNLOAD if ffmpeg_installed else YDL_DOWNLOAD_NO_FFMPEG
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


def download_image_formats(info: dict[str, Any], out_dir: Path) -> list[Path]:
    fmt_list = collect_image_only_formats(info)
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


def _http_download_file(url: str, dest: Path, headers: dict[str, str]) -> None:
    settings = get_settings()
    h = {k: v for k, v in headers.items() if v}
    last_err: Exception | None = None
    for attempt in range(1, settings.network_retry_attempts + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=60) as resp:
                dest.write_bytes(resp.read())
            return
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
            if attempt < settings.network_retry_attempts:
                time.sleep(settings.network_retry_base_delay_sec * attempt)
    if last_err:
        raise last_err


def _finished_hook(finished: list[str]) -> Any:
    def hook(d: dict[str, Any]) -> None:
        if d.get("status") == "finished":
            fn = d.get("filename")
            if fn:
                finished.append(fn)

    return hook
