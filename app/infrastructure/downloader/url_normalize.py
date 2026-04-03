"""Нормализация URL без сайт-специфичных редиректов (TikTok short — в tiktok_fallback)."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def normalize_generic_url(url: str) -> str:
    """Убирает хвостовой слэш пути и трекинг-параметры _r, _t из query."""
    try:
        p = urlparse(url.strip())
    except Exception:
        return url
    if not p.scheme or not p.netloc:
        return url
    keep_q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k not in {"_r", "_t"}]
    return urlunparse((p.scheme, p.netloc, p.path.rstrip("/"), p.params, urlencode(keep_q), ""))
