"""Fallback-скачивание TikTok photo-постов в виде набора изображений."""

from __future__ import annotations

import html as html_module
import json
import logging
import re
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote_plus, urlencode, urlparse, urlunparse

from app.config import get_settings
from app.domain.video_meta import VideoMeta, build_video_meta

logger = logging.getLogger(__name__)

TIKTOK_BROWSER_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru,en;q=0.9",
}

_TT_PHOTO_PATH_RE = re.compile(r"^/@(?P<user>[^/]+)/photo/(?P<id>\d+)/?$", re.IGNORECASE)
_TT_PHOTO_IN_PATH_RE = re.compile(r"/photo/(\d+)(?=[/?#]|$)", re.IGNORECASE)


def tiktok_photo_url_to_video_url(url: str) -> str:
    """Тот же aweme id: SSR для /photo/ не отдаёт webapp.video-detail с imagePost; /video/ — отдаёт.

    yt-dlp TikTokIE матчит только /video/, иначе срабатывает generic и часто падает на чтении HTML.
    """
    raw = (url or "").strip()
    if "/photo/" not in raw.lower():
        return url
    try:
        p = urlparse(raw)
    except Exception:
        return url
    if "tiktok.com" not in (p.netloc or "").lower():
        return url
    path = p.path or ""
    new_path, n = _TT_PHOTO_IN_PATH_RE.subn(r"/video/\1", path)
    if not n:
        return url
    return urlunparse((p.scheme, p.netloc, new_path, p.params, p.query, p.fragment))


def normalize_input_url(url: str) -> str:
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


def is_tiktok_page_url(url: str) -> bool:
    """Страница TikTok (видео/фото/профиль по ссылке с tiktok.com)."""
    u = (url or "").strip().lower()
    return "tiktok.com" in u


def fetch_tiktok_page_html(url: str, *, timeout_sec: float = 60.0) -> str | None:
    """Сырой HTML страницы (для DOM video-desc и fallback photo)."""
    try:
        req = urllib.request.Request(url.strip(), headers=TIKTOK_BROWSER_HEADERS)
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except (urllib.error.URLError, OSError, TimeoutError):
        logger.debug("TikTok: не удалось загрузить HTML: %s", url, exc_info=True)
        return None


def build_video_meta_with_tiktok_page_html(
    info: dict[str, Any],
    page_html: str | None,
) -> VideoMeta:
    """
    Универсальная сборка VideoMeta для TikTok: если в HTML есть video-desc, подменяем description
    (переносы как в браузере), иначе — только поля из info (yt-dlp / JSON).
    """
    if page_html:
        dom = _extract_tiktok_video_desc_from_html(page_html)
        if dom:
            merged = dict(info)
            merged["description"] = dom
            return build_video_meta(merged)
    return build_video_meta(info)


def is_tiktok_photo_url(url: str) -> bool:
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


class _TikTokVideoDescDomParser(HTMLParser):
    """Текст из div[data-e2e=video-desc]: <br> → \\n (как в браузере)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._active = False
        self._div_stack = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {str(k).lower(): (v if v is not None else "") for k, v in attrs}
        if tag == "div" and ad.get("data-e2e") == "video-desc":
            self._active = True
            self._div_stack = 1
            return
        if not self._active:
            return
        if tag == "br":
            self._parts.append("\n")
            return
        if tag == "div":
            self._div_stack += 1

    def handle_endtag(self, tag: str) -> None:
        if not self._active:
            return
        if tag == "div":
            self._div_stack -= 1
            if self._div_stack <= 0:
                self._active = False

    def handle_data(self, data: str) -> None:
        if self._active:
            self._parts.append(data)


def _extract_tiktok_video_desc_from_html(page_html: str) -> str | None:
    """Достаёт описание из разметки страницы (переносы как у <br> в DOM)."""
    if not page_html or "video-desc" not in page_html:
        return None
    p = _TikTokVideoDescDomParser()
    try:
        p.feed(page_html)
        p.close()
    except Exception:
        logger.debug("разбор DOM video-desc не удался", exc_info=True)
        return None
    raw = "".join(p._parts)
    if not raw.strip():
        return None
    t = html_module.unescape(raw)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _iter_dicts(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _iter_dicts(v)
    elif isinstance(node, list):
        for v in node:
            yield from _iter_dicts(v)


def _extract_tiktok_photo_media(html: str) -> tuple[list[str], str | None, str | None]:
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


def download_tiktok_photo_page(url: str, out_dir: Path) -> tuple[list[Path], VideoMeta]:
    fetch_url = tiktok_photo_url_to_video_url(url)
    if fetch_url != url:
        logger.info(
            "TikTok photo: загружаем HTML как /video/ (тот же id), в SSR для /photo/ нет imagePost"
        )
    html = fetch_tiktok_page_html(fetch_url)
    if not html:
        logger.error("не удалось загрузить TikTok photo-страницу")
        return [], VideoMeta.fallback()

    urls, desc, uploader = _extract_tiktok_photo_media(html)
    if not urls:
        thumb, title = _extract_tiktok_oembed(fetch_url, TIKTOK_BROWSER_HEADERS)
        if thumb:
            urls = [thumb]
        if not desc and title:
            desc = title
    if not urls:
        logger.warning("TikTok photo fallback: не найдено ссылок на изображения")
        return [], VideoMeta.fallback()

    logger.info("TikTok photo fallback: найдено изображений: %s", len(urls))
    meta = build_video_meta_with_tiktok_page_html(
        {
            "title": (desc or "").strip(),
            "description": (desc or "").strip(),
            "uploader": (uploader or "").strip(),
        },
        html,
    )

    paths: list[Path] = []
    post_id = "photo"
    m = re.search(r"/photo/(\d+)", url)
    if m:
        post_id = m.group(1)
    for i, img_url in enumerate(urls):
        dest = out_dir / f"tt_photo_{post_id}_{i}.jpg"
        try:
            _http_download_file(img_url, dest, TIKTOK_BROWSER_HEADERS)
            paths.append(dest)
        except (urllib.error.URLError, OSError, TimeoutError):
            logger.exception("скачивание TikTok photo кадра %s не удалось", i)
    return paths, meta
