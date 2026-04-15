"""URL normalization without site-specific redirects (TikTok short is in tiktok_fallback)."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def normalize_generic_url(url: str) -> str:
    """Removes trailing path slash and tracking params _r, _t from query."""
    try:
        p = urlparse(url.strip())
    except Exception:
        return url
    if not p.scheme or not p.netloc:
        return url
    keep_q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k not in {"_r", "_t"}]
    return urlunparse((p.scheme, p.netloc, p.path.rstrip("/"), p.params, urlencode(keep_q), ""))
