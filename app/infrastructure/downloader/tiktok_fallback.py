"""Fallback-скачивание TikTok photo-постов в виде набора изображений."""

from __future__ import annotations

import base64
import hashlib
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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
    "Referer": "https://www.tiktok.com/",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
}

_TT_PHOTO_PATH_RE = re.compile(
    r"^/@(?P<user>[^/]+)/photo/(?P<id>\d+)/?$", re.IGNORECASE
)
_TT_PHOTO_IN_PATH_RE = re.compile(r"/photo/(\d+)(?=[/?#]|$)", re.IGNORECASE)
_TT_VIDEO_PATH_RE = re.compile(
    r"^/@(?P<user>[^/]+)/video/(?P<id>\d+)/?$", re.IGNORECASE
)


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
    keep_q = [
        (k, v)
        for k, v in parse_qsl(p.query, keep_blank_values=True)
        if k not in {"_r", "_t"}
    ]
    return urlunparse(
        (p.scheme, p.netloc, p.path.rstrip("/"), p.params, urlencode(keep_q), "")
    )


def is_tiktok_page_url(url: str) -> bool:
    """Страница TikTok (видео/фото/профиль по ссылке с tiktok.com)."""
    u = (url or "").strip().lower()
    return "tiktok.com" in u


def _b64_decode_loose(data: str) -> bytes:
    """Декодирование base64 из атрибута class (как в yt-dlp TikTokIE)."""
    s = (data or "").strip()
    if not s:
        raise ValueError("empty b64")
    pad = (-len(s)) % 4
    if pad:
        s += "=" * pad
    return base64.b64decode(s, validate=False)


def _p_elem_class_by_id(html: str, elem_id: str) -> str | None:
    eid = re.escape(elem_id)
    pat1 = rf'<p\b[^>]*\bid=["\']{eid}["\'][^>]*\bclass=["\']([^"\']*)["\']'
    pat2 = rf'<p\b[^>]*\bclass=["\']([^"\']*)["\'][^>]*\bid=["\']{eid}["\']'
    for pat in (pat1, pat2):
        m = re.search(pat, html, re.I | re.DOTALL)
        if m:
            return m.group(1).strip()
    return None


def _solve_tiktok_waf_challenge_cookies(webpage: str) -> dict[str, str] | None:
    """
    TikTok отдаёт страницу «Please wait…» + challenge в <p id=cs class=base64(json)>.
    Алгоритм совпадает с yt_dlp.extractor.tiktok.TikTokBaseIE._solve_challenge_and_set_cookies.
    """
    if "Please wait..." not in webpage:
        return None
    cs_b64 = _p_elem_class_by_id(webpage, "cs")
    if not cs_b64:
        return None
    try:
        raw = _b64_decode_loose(cs_b64)
        challenge_data: Any = json.loads(raw.decode("utf-8"))
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError, OSError):
        logger.debug("TikTok WAF: не разобрали payload в id=cs", exc_info=True)
        return None
    if not isinstance(challenge_data, dict):
        return None
    v = challenge_data.get("v")
    if not isinstance(v, dict):
        return None
    a_raw = v.get("a")
    c_raw = v.get("c")
    if not isinstance(a_raw, str) or not isinstance(c_raw, str):
        return None
    try:
        a_bytes = _b64_decode_loose(a_raw)
        expected_digest = _b64_decode_loose(c_raw)
    except (ValueError, OSError):
        logger.debug("TikTok WAF: не декодировали v.a / v.c", exc_info=True)
        return None
    base_hash = hashlib.sha256(a_bytes)
    solved = False
    for i in range(1_000_001):
        h = base_hash.copy()
        h.update(str(i).encode())
        if h.digest() == expected_digest:
            challenge_data["d"] = base64.b64encode(str(i).encode()).decode()
            solved = True
            break
    if not solved:
        logger.warning("TikTok WAF: не удалось подобрать challenge (hash)")
        return None
    wci_name = _p_elem_class_by_id(webpage, "wci")
    if not wci_name:
        logger.warning("TikTok WAF: нет id=wci (имя cookie)")
        return None
    wci_value = base64.b64encode(
        json.dumps(challenge_data, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    out: dict[str, str] = {wci_name: wci_value}
    rci_name = _p_elem_class_by_id(webpage, "rci")
    rci_val = _p_elem_class_by_id(webpage, "rs")
    if rci_name and rci_val:
        out[rci_name] = rci_val
    return out


def fetch_tiktok_page_html(url: str, *, timeout_sec: float = 60.0) -> str | None:
    """Сырой HTML страницы (для DOM video-desc и fallback photo). При WAF — один retry с cookie."""

    def _get(cookie_header: str | None) -> str | None:
        h = {k: v for k, v in TIKTOK_BROWSER_HEADERS.items() if v}
        if cookie_header:
            h["Cookie"] = cookie_header
        try:
            req = urllib.request.Request(url.strip(), headers=h)
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except (urllib.error.URLError, OSError, TimeoutError):
            logger.debug("TikTok: не удалось загрузить HTML: %s", url, exc_info=True)
            return None

    body = _get(None)
    if body is None:
        return None
    if "Please wait..." in body and "__UNIVERSAL_DATA_FOR_REHYDRATION__" not in body:
        cookies = _solve_tiktok_waf_challenge_cookies(body)
        if cookies:
            ck = "; ".join(f"{k}={v}" for k, v in cookies.items())
            retry = _get(ck)
            if retry and len(retry) > len(body):
                logger.info(
                    "TikTok: повторный GET после WAF-challenge, байт %s → %s",
                    len(body),
                    len(retry),
                )
                return retry
            if retry and "__UNIVERSAL_DATA_FOR_REHYDRATION__" in retry:
                logger.info("TikTok: повторный GET после WAF-challenge (есть SSR)")
                return retry
    return body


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


def _merge_slide_url_lists(primary: list[str], extra: list[str]) -> list[str]:
    """Порядок: сначала primary, затем новые из extra; дедуп по полной строке URL."""
    seen = set(primary)
    out = list(primary)
    for u in extra:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _fetch_identity(url: str) -> tuple[str, str, str]:
    """Схема, хост без www, path — чтобы не дублировать запросы с разными query."""
    try:
        p = urlparse((url or "").strip())
        host = (p.netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        path = (p.path or "").rstrip("/")
        return (p.scheme or "https", host, path)
    except Exception:
        return ("", "", "")


def _tiktok_seo_canonical_url(html: str) -> str | None:
    """Канонический URL из SSR (gallery-dl: без webapp.video-detail часто помогает повторный GET)."""
    root = _extract_json_blob(html, "__UNIVERSAL_DATA_FOR_REHYDRATION__")
    if not root:
        return None
    scope = root.get("__DEFAULT_SCOPE__")
    if not isinstance(scope, dict):
        return None
    seo = scope.get("seo.abtest")
    if not isinstance(seo, dict):
        return None
    c = seo.get("canonical")
    if isinstance(c, str) and c.strip().startswith("http"):
        return c.strip()
    return None


def _tiktok_photo_alt_url_from_video_page_url(video_page_url: str) -> str | None:
    """@user/video/id → @user/photo/id (тот же aweme) для добора SSR карусели."""
    try:
        p = urlparse((video_page_url or "").strip())
    except Exception:
        return None
    if "tiktok.com" not in (p.netloc or "").lower():
        return None
    m = _TT_VIDEO_PATH_RE.match((p.path or "").rstrip("/"))
    if not m:
        return None
    user, vid = m.group("user"), m.group("id")
    new_path = f"/@{user}/photo/{vid}"
    return urlunparse((p.scheme or "https", p.netloc, new_path, "", "", ""))


def _photo_page_supplement_url(original_url: str, fetch_url: str) -> str | None:
    """Для /photo/ — исходная ссылка; для /video/ — парный /photo/ с тем же id."""
    if is_tiktok_photo_url(original_url):
        return normalize_input_url(original_url.strip())
    return _tiktok_photo_alt_url_from_video_page_url(fetch_url)


def _pick_richest_html_for_meta(*chunks: str | None) -> str | None:
    """Страница с подписью/DOM или тяжелее SSR — для build_video_meta_with_tiktok_page_html."""
    nonempty = [h for h in chunks if h]
    if not nonempty:
        return None
    markers = (
        "webapp.video-detail",
        "imagepost",
        "swiper-slide",
        "video-desc",
        "photo-desc",
        "desc-span-",
    )
    ranked = sorted(nonempty, key=len, reverse=True)
    for m in markers:
        ml = m.lower()
        for h in ranked:
            if ml in h.lower():
                return h
    return ranked[0]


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


# Корневой контейнер описания в веб-клиенте TikTok (фото и видео).
_TIKTOK_DESC_ROOT_E2E = frozenset(
    {
        "video-desc",
        "browse-video-desc",
        "photo-desc",
        "browse-photo-desc",
    }
)


class _TikTokVideoDescDomParser(HTMLParser):
    """Текст из div[data-e2e=video-desc|…]: <br> → \\n (как в браузере)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._active = False
        self._div_stack = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {str(k).lower(): (v if v is not None else "") for k, v in attrs}
        e2e = (ad.get("data-e2e") or "").strip().lower()
        if tag == "div" and e2e in _TIKTOK_DESC_ROOT_E2E:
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


def _extract_tiktok_video_desc_from_div(page_html: str) -> str | None:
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


_DESC_SPAN_RE = re.compile(
    r'<span[^>]*\bdata-e2e=(?:"|\')desc-span-\d+(?:"|\')[^>]*>(.*?)</span>',
    re.IGNORECASE | re.DOTALL,
)


def _extract_tiktok_desc_from_desc_spans(page_html: str) -> str | None:
    """Fallback: сегменты data-e2e=desc-span-N и <br> между ними → переносы строк."""
    if "desc-span-" not in page_html.lower():
        return None
    pieces: list[str] = []
    last_end = 0
    is_first = True
    for m in _DESC_SPAN_RE.finditer(page_html):
        gap = page_html[last_end : m.start()]
        if not is_first and re.search(r"<br\s*/?>", gap, re.I):
            pieces.append("\n")
        is_first = False
        inner_html = m.group(1)
        plain = html_module.unescape(re.sub(r"<[^>]+>", "", inner_html))
        plain = plain.replace("\u00a0", " ")
        pieces.append(plain)
        last_end = m.end()
    full = "".join(pieces)
    full = re.sub(r"[ \t]+\n", "\n", full)
    full = re.sub(r"\n{3,}", "\n\n", full)
    full = full.strip()
    return full or None


def _extract_tiktok_video_desc_from_html(page_html: str) -> str | None:
    """Описание из DOM: контейнер video-desc / photo-desc или сегменты desc-span-*."""
    if not page_html:
        return None
    low = page_html.lower()
    if not any(
        x in low
        for x in (
            "video-desc",
            "browse-video-desc",
            "photo-desc",
            "browse-photo-desc",
            "desc-span-",
        )
    ):
        return None
    from_div = _extract_tiktok_video_desc_from_div(page_html)
    # desc-span ищется по всему HTML — на странице видео попадают подписи из рекомендаций;
    # поэтому контейнер data-e2e=video-desc всегда приоритетнее, если там есть текст.
    if from_div:
        return from_div
    return _extract_tiktok_desc_from_desc_spans(page_html)


def _iter_dicts(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _iter_dicts(v)
    elif isinstance(node, list):
        for v in node:
            yield from _iter_dicts(v)


def _is_likely_tiktok_avatar_or_sticker_url(u: str) -> bool:
    low = u.lower()
    return (
        "avatar" in low
        or "aweme-avatar" in low
        or "100x100" in low
        or "shrink:" in low
        or "tiktok-obj/image/tiktok" in low
    )


def _best_url_from_image_dict(img: dict) -> str | None:
    """Один URL на элемент карусели: web отдаёт imageURL и/или displayImage (urlList / url_list)."""
    if not isinstance(img, dict):
        return None
    direct = img.get("url") or img.get("downloadAddr") or img.get("playAddr")
    if isinstance(direct, str) and direct.startswith("http"):
        return direct
    for key in (
        "imageURL",
        "displayImage",
        "thumbnail",
        "imageUrl",
        "bitrateImage",
        "dynamicCover",
    ):
        obj = img.get(key)
        if not isinstance(obj, dict):
            continue
        for ul_key in ("urlList", "url_list"):
            candidates = obj.get(ul_key)
            if not isinstance(candidates, list):
                continue
            for u in candidates:
                if isinstance(u, str) and u.startswith("http"):
                    return u
    return None


def _iter_image_post_image_lists(blob: dict[str, Any]) -> Any:
    """Все массивы images/imageInfos из каждого вложенного imagePost (SSR часто дублирует пост разной полноты)."""
    for d in _iter_dicts(blob):
        img_post = d.get("imagePost")
        if not isinstance(img_post, dict):
            continue
        imgs = img_post.get("images") or img_post.get("imageInfos") or []
        if isinstance(imgs, list) and imgs:
            yield imgs


def _best_url_from_srcset(srcset: str) -> str | None:
    """Берём URL с максимальным width из srcset (или последний фрагмент)."""
    best_u: str | None = None
    best_w = -1
    for part in (srcset or "").split(","):
        part = part.strip()
        if not part:
            continue
        bits = part.split()
        if not bits:
            continue
        u = bits[0].strip()
        w = -1
        for b in bits[1:]:
            if b.endswith("w"):
                try:
                    w = max(w, int(b[:-1]))
                except ValueError:
                    pass
        if w >= best_w:
            best_w = w
            best_u = u
    return best_u


def _img_url_from_slide_attrs(ad: dict[str, str]) -> str | None:
    for key in ("src", "data-src", "data-echo", "data-original"):
        v = (ad.get(key) or "").strip()
        if v.startswith("//"):
            return "https:" + v
        if v.startswith("http"):
            return v
    ss = (ad.get("srcset") or "").strip()
    if ss:
        u = _best_url_from_srcset(ss)
        if u:
            if u.startswith("//"):
                return "https:" + u
            if u.startswith("http"):
                return u
    return None


def _looks_like_tiktok_slide_cdn_url(u: str) -> bool:
    if not u.startswith("http"):
        return False
    if _is_likely_tiktok_avatar_or_sticker_url(u):
        return False
    try:
        host = (urlparse(u).netloc or "").lower()
    except Exception:
        return False
    if not any(
        x in host
        for x in (
            "tiktokcdn",
            "tiktokcdn-us",
            "ttwstatic",
            "ibytedtos",
            "byteoversea",
            "tiktok",
        )
    ):
        return False
    return bool(re.search(r"\.(jpe?g|webp|png)(\?|$)", u, re.I))


class _SwiperSlideImgParser(HTMLParser):
    """URL из <div class=swiper-slide> + <img> (без swiper-slide-duplicate — loop Swiper)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.urls: list[str] = []
        self._in_slide = False
        self._div_depth = 0
        self._got_img = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {str(k).lower(): (v if v is not None else "") for k, v in attrs}
        classes = (ad.get("class") or "").lower()
        if (
            tag == "div"
            and "swiper-slide" in classes
            and "swiper-slide-duplicate" not in classes
        ):
            self._in_slide = True
            self._div_depth = 1
            self._got_img = False
            return
        if self._in_slide:
            if tag == "div":
                self._div_depth += 1
            if not self._got_img and tag in ("img", "source"):
                u = _img_url_from_slide_attrs(ad)
                if u and _looks_like_tiktok_slide_cdn_url(u):
                    self.urls.append(html_module.unescape(u))
                    self._got_img = True

    def handle_endtag(self, tag: str) -> None:
        if not self._in_slide:
            return
        if tag == "div":
            self._div_depth -= 1
            if self._div_depth <= 0:
                self._in_slide = False
                self._div_depth = 0


def _extract_swiper_slide_image_urls(page_html: str) -> list[str]:
    if "swiper-slide" not in page_html.lower():
        return []
    p = _SwiperSlideImgParser()
    try:
        p.feed(page_html)
        p.close()
    except Exception:
        logger.debug("разбор swiper-slide для TikTok photo не удался", exc_info=True)
        return []
    return p.urls


_PHOTOMODE_ESCAPED_RE = re.compile(
    r'https:\\/\\/[^"\\]+?(?:photomode|tplv-photomode)[^"\\]+?\.(?:jpe?g|webp)',
    re.IGNORECASE,
)
_PHOTOMODE_PLAIN_RE = re.compile(
    r"https://[^\s\"'<>]+?(?:photomode|tplv-photomode)[^\s\"'<>]+?\.(?:jpe?g|webp)(?:\?[^\s\"'<>]*)?",
    re.IGNORECASE,
)
# Вариант без подстроки photomode: tos-*-i-photomode-* в пути (короткий сегмент перед файлом).
_TIKTOK_PHOTO_TOS_PLAIN_RE = re.compile(
    r"https://[^\s\"'<>]+?/tos-[^/\s\"'<>]+?-photomode-[^/\s\"'<>]+?/[^\s\"'<>]+?\.(?:jpe?g|webp)(?:\?[^\s\"'<>]*)?",
    re.IGNORECASE,
)
_TIKTOK_PHOTO_TOS_ESCAPED_RE = re.compile(
    r'https:\\/\\/[^"\\]+?/tos-[^"\\/]+?-photomode-[^"\\/]+?/[^"\\]+?\.(?:jpe?g|webp)',
    re.IGNORECASE,
)


def _extract_tiktok_photo_media(html: str) -> tuple[list[str], str | None, str | None]:
    blobs: list[dict[str, Any]] = []
    for sid in ("__UNIVERSAL_DATA_FOR_REHYDRATION__", "SIGI_STATE", "__NEXT_DATA__"):
        b = _extract_json_blob(html, sid)
        if b:
            blobs.append(b)

    image_urls: list[str] = []
    desc: str | None = None
    uploader: str | None = None
    # Как в 1467a4e: дедуп только по полной строке URL. Дедуп по path ломал карусели
    # (разные слайды с одинаковым path и разными query / зеркала CDN).
    seen_urls: set[str] = set()

    def add_slide_url(u: str) -> None:
        if not u.startswith("http") or u in seen_urls:
            return
        if _is_likely_tiktok_avatar_or_sticker_url(u):
            return
        seen_urls.add(u)
        image_urls.append(u)

    for blob in blobs:
        for imgs in _iter_image_post_image_lists(blob):
            for img in imgs:
                if isinstance(img, str) and img.startswith("http"):
                    add_slide_url(img)
                    continue
                u = _best_url_from_image_dict(img) if isinstance(img, dict) else None
                if u:
                    add_slide_url(u)

        for d in _iter_dicts(blob):
            if not desc:
                v = d.get("desc") or d.get("description")
                if isinstance(v, str) and v.strip():
                    desc = v.strip()
            if not uploader:
                v = d.get("uniqueId") or d.get("author")
                if isinstance(v, str) and v.strip():
                    uploader = v.strip()

    for c in _PHOTOMODE_ESCAPED_RE.findall(html):
        u = c.replace("\\/", "/").replace("\\u002F", "/")
        if u.startswith("https://"):
            add_slide_url(u)

    for u in _PHOTOMODE_PLAIN_RE.findall(html):
        add_slide_url(u)

    for c in _TIKTOK_PHOTO_TOS_ESCAPED_RE.findall(html):
        u = c.replace("\\/", "/").replace("\\u002F", "/")
        if u.startswith("https://"):
            add_slide_url(u)

    for u in _TIKTOK_PHOTO_TOS_PLAIN_RE.findall(html):
        add_slide_url(u)

    for u in _extract_swiper_slide_image_urls(html):
        add_slide_url(u)

    if not image_urls:
        escaped_candidates = re.findall(
            r'https:\\/\\/[^"\\]+(?:jpe?g|png|webp)(?:\\u002F[^"\\]*)?',
            html,
            re.IGNORECASE,
        )
        for c in escaped_candidates:
            u = c.replace("\\/", "/").replace("\\u002F", "/")
            if u.startswith("https://") and not _is_likely_tiktok_avatar_or_sticker_url(
                u
            ):
                add_slide_url(u)

    if not image_urls:
        direct_candidates = re.findall(
            r"https://[^\"' <>()]+(?:jpe?g|png|webp)(?:\?[^\"' <>()]*)?",
            html,
            re.IGNORECASE,
        )
        for u in direct_candidates:
            if not _is_likely_tiktok_avatar_or_sticker_url(u):
                add_slide_url(u)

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


def _extract_tiktok_oembed(
    url: str, headers: dict[str, str]
) -> tuple[str | None, str | None]:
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


def tiktok_oembed_title(url: str) -> str | None:
    """Поле title из oEmbed TikTok (часто совпадает с подписью к посту)."""
    raw = normalize_input_url((url or "").strip())
    if not raw:
        return None
    _, title = _extract_tiktok_oembed(raw, TIKTOK_BROWSER_HEADERS)
    if isinstance(title, str) and title.strip():
        return title.strip()
    return None


def tiktok_caption_from_page_or_oembed(url: str) -> str | None:
    """
    Текст подписи без yt-dlp: DOM страницы или oEmbed.
    Нужен при cache hit в чате, когда file_id уже есть, а описание не сохранялось.
    """
    raw = normalize_input_url((url or "").strip())
    if not raw or not is_tiktok_page_url(raw):
        return None
    ph = fetch_tiktok_page_html(raw)
    if ph:
        vm = build_video_meta_with_tiktok_page_html(
            {"title": "", "description": "", "uploader": ""},
            ph,
        )
        if (vm.caption or "").strip():
            return vm.caption
    ot = tiktok_oembed_title(raw)
    if ot:
        return build_video_meta({"title": "", "description": ot, "uploader": ""}).caption
    return None


def download_tiktok_photo_page(url: str, out_dir: Path) -> tuple[list[Path], VideoMeta]:
    fetch_url = tiktok_photo_url_to_video_url(url)
    if fetch_url != url:
        logger.info(
            "TikTok photo: загружаем HTML как /video/ (тот же id), в SSR для /photo/ нет imagePost"
        )

    html_primary = fetch_tiktok_page_html(fetch_url)
    html_for_meta: list[str | None] = [html_primary]
    if not html_primary:
        logger.error("не удалось загрузить TikTok photo-страницу")
        return [], VideoMeta.fallback()

    urls, desc, uploader = _extract_tiktok_photo_media(html_primary)
    tried: set[tuple[str, str, str]] = {_fetch_identity(fetch_url)}

    # Повторный GET по canonical из SSR (паттерн gallery-dl): другой путь/хост → полнее webapp.video-detail.
    canon = _tiktok_seo_canonical_url(html_primary)
    if canon:
        canon_norm = normalize_input_url(canon)
        canon_fetch = (
            tiktok_photo_url_to_video_url(canon_norm)
            if is_tiktok_photo_url(canon_norm)
            else canon_norm
        )
        cid = _fetch_identity(canon_fetch)
        if cid not in tried:
            tried.add(cid)
            html_canon = fetch_tiktok_page_html(canon_fetch)
            if html_canon:
                html_for_meta.append(html_canon)
                u_canon, d_canon, up_canon = _extract_tiktok_photo_media(html_canon)
                merged = _merge_slide_url_lists(urls, u_canon)
                if len(merged) > len(urls):
                    logger.info(
                        "TikTok photo: добор по seo.abtest.canonical, слайдов %s → %s",
                        len(urls),
                        len(merged),
                    )
                urls = merged
                desc = desc or d_canon
                uploader = uploader or up_canon

    # Мало кадров: исходный /photo/ или пара @user/photo/id для ссылки /video/.
    if len(urls) <= 1:
        supp = _photo_page_supplement_url(url, fetch_url)
        if supp:
            sid = _fetch_identity(supp)
            if sid not in tried:
                tried.add(sid)
                html_supp = fetch_tiktok_page_html(supp)
                if html_supp:
                    html_for_meta.append(html_supp)
                    u_supp, d_supp, up_supp = _extract_tiktok_photo_media(html_supp)
                    merged = _merge_slide_url_lists(urls, u_supp)
                    if len(merged) > len(urls):
                        logger.info(
                            "TikTok photo: добор HTML страницы /photo/, слайдов %s → %s",
                            len(urls),
                            len(merged),
                        )
                    urls = merged
                    desc = desc or d_supp
                    uploader = uploader or up_supp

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
    meta_html = _pick_richest_html_for_meta(*html_for_meta)
    meta = build_video_meta_with_tiktok_page_html(
        {
            "title": (desc or "").strip(),
            "description": (desc or "").strip(),
            "uploader": (uploader or "").strip(),
        },
        meta_html,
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
