"""
HTTP к страницам TikTok (HTML для SSR/DOM).

WAF: при ответе «Please wait…» без __UNIVERSAL_DATA__ — извлекаем challenge из
страницы, решаем SHA256-перебор как в yt_dlp.extractor.tiktok.TikTokBaseIE, повторяем GET с Cookie.

Персистентного кеша HTML нет: каждый вызов fetch_tiktok_page_html — сетевой запрос
(кроме повторного GET внутри одного вызова после решения challenge).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any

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


def solve_tiktok_waf_challenge_cookies(webpage: str) -> dict[str, str] | None:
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
    """Сырой HTML страницы TikTok. При WAF — один повторный GET с cookie challenge."""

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
        cookies = solve_tiktok_waf_challenge_cookies(body)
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
