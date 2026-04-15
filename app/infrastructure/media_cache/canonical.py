"""URL normalization for cache key."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# Same aweme: keep /@u/photo/<id> and /@u/video/<id> as one cache key.
_TIKTOK_PHOTO_ID_IN_PATH = re.compile(r"/photo/(\d+)(?=/|$|\?|#)", re.IGNORECASE)

# Common tracking params (do not affect actual resource).
_STRIP_QUERY_KEYS = frozenset(
    k.lower()
    for k in (
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_content",
        "utm_term",
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "_ga",
        "igshid",
    )
)


def canonical_media_url(url: str) -> str:
    raw = url.strip()
    if not raw:
        return raw
    p = urlparse(raw)
    if not p.scheme:
        p = urlparse("https://" + raw)
    netloc = (p.netloc or "").lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    if netloc == "m.tiktok.com":
        netloc = "tiktok.com"
    path = p.path or ""
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    # Do not modify short domains: redirect expansion path is different.
    host = netloc.split(":")[0]
    if (host == "tiktok.com" or host.endswith(".tiktok.com")) and not host.startswith(
        ("vm.", "vt.")
    ):
        path = _TIKTOK_PHOTO_ID_IN_PATH.sub(r"/video/\1", path)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k.lower() not in _STRIP_QUERY_KEYS]
    q.sort(key=lambda x: x[0].lower())
    new_query = urlencode(q)
    return urlunparse((p.scheme.lower(), netloc, path, "", new_query, ""))


def media_url_fingerprint(url: str) -> str:
    """SHA-256 hex of canonical URL."""
    c = canonical_media_url(url)
    return hashlib.sha256(c.encode("utf-8")).hexdigest()


def text_may_contain_incomplete_link(text: str) -> bool:
    """Heuristic for "looks like broken URL fragment" user hint."""
    s = text.strip().lower()
    if not s:
        return False
    if re.search(r"\bhttps?://", s):
        return True
    if "www." in s and "." in s:
        return True
    if "tiktok.com" in s or "vm.tiktok.com" in s or "vt.tiktok.com" in s:
        return True
    if "instagram.com" in s or "youtu.be" in s or "youtube.com" in s:
        return True
    return False
