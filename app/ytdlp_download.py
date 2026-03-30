"""Скачивание медиа через yt-dlp: видео, плейлист или набор изображений."""

from __future__ import annotations

import json
import logging
import re
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote_plus, urlencode, urlparse, urlunparse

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
_MIN_VALID_VIDEO_BYTES = 64 * 1024

_TT_PHOTO_PATH_RE = re.compile(r"^/@(?P<user>[^/]+)/photo/(?P<id>\d+)/?$", re.IGNORECASE)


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


def _normalize_input_url(url: str) -> str:
    """Удаляет трекинг-параметры, мешающие извлечению."""
    try:
        p = urlparse(url.strip())
    except Exception:
        return url
    if not p.scheme or not p.netloc:
        return url
    host = (p.netloc or "").lower()
    if host in {"vt.tiktok.com", "vm.tiktok.com"}:
        try:
            req = urllib.request.Request(
                url.strip(),
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/122.0.0.0 Safari/537.36"
                    )
                },
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                redirected = resp.geturl()
            if redirected:
                p = urlparse(redirected.strip())
        except Exception:
            logger.debug("не удалось развернуть short TikTok URL: %s", url)
    keep_q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k not in {"_r", "_t"}]
    return urlunparse((p.scheme, p.netloc, p.path.rstrip("/"), p.params, urlencode(keep_q), ""))


def _is_tiktok_photo_url(url: str) -> bool:
    raw = (url or "").strip()
    low = raw.lower()
    if "tiktok.com" in low and "/photo/" in low:
        return True
    try:
        p = urlparse(raw)
    except Exception:
        return False
    host = (p.netloc or "").lower()
    if "tiktok.com" not in host:
        return False
    return bool(_TT_PHOTO_PATH_RE.match((p.path or "").rstrip("/")))


def _tiktok_photo_to_video_url(url: str) -> str | None:
    try:
        p = urlparse(url.strip())
    except Exception:
        return None
    if "tiktok.com" not in (p.netloc or "").lower():
        return None
    m = _TT_PHOTO_PATH_RE.match(p.path or "")
    if not m:
        return None
    user = m.group("user")
    post_id = m.group("id")
    return f"{p.scheme or 'https'}://www.tiktok.com/@{user}/video/{post_id}"


def _extract_json_blob(html: str, script_id: str) -> dict[str, Any] | None:
    m = re.search(
        rf"<script[^>]*\bid=(?:\"|'){re.escape(script_id)}(?:\"|')[^>]*>(.*?)</script>",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if not m:
        return None
    raw = m.group(1).strip()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _iter_dicts(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _iter_dicts(v)
    elif isinstance(node, list):
        for v in node:
            yield from _iter_dicts(v)


def _extract_tiktok_photo_media(html: str) -> tuple[list[str], str | None, str | None]:
    """Возвращает (urls картинок, описание, uploader) из TikTok photo-страницы."""
    blobs: list[dict[str, Any]] = []
    for sid in ("__UNIVERSAL_DATA_FOR_REHYDRATION__", "SIGI_STATE", "__NEXT_DATA__"):
        b = _extract_json_blob(html, sid)
        if b:
            blobs.append(b)

    image_urls: list[str] = []
    desc: str | None = None
    uploader: str | None = None
    seen: set[str] = set()

    for blob in blobs:
        for d in _iter_dicts(blob):
            img_post = d.get("imagePost")
            if isinstance(img_post, dict):
                imgs = img_post.get("images") or []
                if isinstance(imgs, list):
                    for img in imgs:
                        if not isinstance(img, dict):
                            continue
                        url_obj = img.get("imageURL") or {}
                        if not isinstance(url_obj, dict):
                            continue
                        candidates = url_obj.get("urlList") or []
                        if not isinstance(candidates, list):
                            continue
                        for u in candidates:
                            if isinstance(u, str) and u.startswith("http") and u not in seen:
                                seen.add(u)
                                image_urls.append(u)
                                break

            if not desc:
                v = d.get("desc") or d.get("description")
                if isinstance(v, str) and v.strip():
                    desc = v.strip()
            if not uploader:
                v = d.get("uniqueId") or d.get("author")
                if isinstance(v, str) and v.strip():
                    uploader = v.strip()

    if not image_urls:
        # В некоторых ответах TikTok URL картинок есть только как escaped-строки.
        escaped_candidates = re.findall(
            r'https:\\/\\/[^"\\]+(?:jpe?g|png|webp)(?:\\u002F[^"\\]*)?',
            html,
            re.IGNORECASE,
        )
        for c in escaped_candidates:
            u = c.replace("\\/", "/").replace("\\u002F", "/")
            if u.startswith("https://") and u not in seen:
                seen.add(u)
                image_urls.append(u)

    if not image_urls:
        direct_candidates = re.findall(
            r"https://[^\"' <>()]+(?:jpe?g|png|webp)(?:\?[^\"' <>()]*)?",
            html,
            re.IGNORECASE,
        )
        for u in direct_candidates:
            if u not in seen:
                seen.add(u)
                image_urls.append(u)

    if not image_urls:
        # Минимальный fallback: берём og:image, если JSON-структуры не распарсились.
        for pat in (
            r'<meta[^>]+property=(?:"|\')og:image(?:"|\')[^>]+content=(?:"|\')([^"\']+)(?:"|\')',
            r'<meta[^>]+content=(?:"|\')([^"\']+)(?:"|\')[^>]+property=(?:"|\')og:image(?:"|\')',
            r'<meta[^>]+name=(?:"|\')twitter:image(?:"|\')[^>]+content=(?:"|\')([^"\']+)(?:"|\')',
            r'<meta[^>]+content=(?:"|\')([^"\']+)(?:"|\')[^>]+name=(?:"|\')twitter:image(?:"|\')',
        ):
            m = re.search(pat, html, re.IGNORECASE)
            if not m:
                continue
            img_url = m.group(1).strip()
            if img_url.startswith("http"):
                image_urls.append(img_url)
                break

    return image_urls, desc, uploader


def _extract_tiktok_oembed(url: str, headers: dict[str, str]) -> tuple[str | None, str | None]:
    """Пробует достать thumbnail/title через публичный oEmbed."""
    try:
        oembed_url = "https://www.tiktok.com/oembed?url=" + quote_plus(url)
        req = urllib.request.Request(oembed_url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if not isinstance(data, dict):
            return None, None
        thumb = data.get("thumbnail_url")
        title = data.get("title")
        thumb_s = thumb.strip() if isinstance(thumb, str) else None
        title_s = title.strip() if isinstance(title, str) else None
        return thumb_s, title_s
    except Exception:
        return None, None


def _download_tiktok_photo_page(url: str, out_dir: Path) -> tuple[list[Path], VideoMeta]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ru,en;q=0.9",
    }
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except (urllib.error.URLError, OSError, TimeoutError):
        logger.exception("не удалось загрузить TikTok photo-страницу")
        return [], VideoMeta.fallback()

    urls, desc, uploader = _extract_tiktok_photo_media(html)
    if not urls:
        thumb, title = _extract_tiktok_oembed(url, headers)
        if thumb:
            urls = [thumb]
        if not desc and title:
            desc = title
    if not urls:
        logger.warning("TikTok photo fallback: не найдено ссылок на изображения")
        return [], VideoMeta.fallback()

    logger.info("TikTok photo fallback: найдено изображений: %s", len(urls))

    # Синтетический info для построения читаемых title/description/caption.
    meta = build_video_meta(
        {
            "title": (desc or "").strip(),
            "description": (desc or "").strip(),
            "uploader": (uploader or "").strip(),
        }
    )

    paths: list[Path] = []
    post_id = "photo"
    m = re.search(r"/photo/(\d+)", url)
    if m:
        post_id = m.group(1)
    for i, img_url in enumerate(urls):
        dest = out_dir / f"tt_photo_{post_id}_{i}.jpg"
        try:
            _http_download_file(img_url, dest, headers)
            paths.append(dest)
        except (urllib.error.URLError, OSError, TimeoutError):
            logger.exception("скачивание TikTok photo кадра %s не удалось", i)
    return paths, meta


def _is_valid_video_fallback(path: Path | None, meta: VideoMeta) -> bool:
    if not path or not path.exists():
        return False
    try:
        size = path.stat().st_size
    except OSError:
        return False
    if size < _MIN_VALID_VIDEO_BYTES:
        return False
    # Для подозрительных tiny-видео без описания считаем fallback невалидным.
    if not (meta.title or "").strip() and not (meta.description or "").strip():
        return False
    return True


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
    normalized_url = _normalize_input_url(url)
    is_tt_photo = _is_tiktok_photo_url(normalized_url)

    # Для /photo/ сначала пытаемся прямой fallback без yt-dlp:
    # этот формат часто не поддерживается extract_info и роняет весь сценарий.
    if is_tt_photo:
        logger.warning("TikTok photo precheck: url=%s", normalized_url)
        paths, meta = _download_tiktok_photo_page(normalized_url, out_dir)
        paths = [p for p in paths if p.exists()]
        if paths:
            return DownloadResult.gallery(paths, meta)
        logger.warning("TikTok photo fallback до yt-dlp не дал файлов, пробуем /video/{id}")
        video_alt_url = _tiktok_photo_to_video_url(normalized_url)
        if video_alt_url:
            path, meta_v = _download_single_video_file(video_alt_url, out_dir, inline=inline)
            if _is_valid_video_fallback(path, meta_v):
                return DownloadResult.video(path, meta_v)
            logger.warning("TikTok /video fallback дал невалидный файл, пропускаем")
        # Не вызываем extract_info повторно для /photo/: он стабильно падает Unsupported URL.
        return DownloadResult.video(None, meta_fb)

    try:
        with yt_dlp.YoutubeDL({**YDL_OPTS_BASE}) as ydl:
            info = ydl.extract_info(normalized_url, download=False)
    except Exception:
        if is_tt_photo:
            paths, meta = _download_tiktok_photo_page(normalized_url, out_dir)
            paths = [p for p in paths if p.exists()]
            if paths:
                return DownloadResult.gallery(paths, meta)
        logger.exception("yt-dlp: extract_info не удался")
        return DownloadResult.video(None, meta_fb)

    if not info:
        return DownloadResult.video(None, meta_fb)

    meta = build_video_meta(info)

    # Плейлист (несколько элементов)
    if info.get("_type") == "playlist" and info.get("entries"):
        entries = [e for e in (info.get("entries") or []) if e]
        if len(entries) >= 1:
            paths = _download_playlist_files(normalized_url, out_dir, inline=inline)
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
    path, meta_v = _download_single_video_file(normalized_url, out_dir, inline=inline)
    return DownloadResult.video(path, meta_v)
