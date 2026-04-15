"""Domain policies for selecting download result format."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

_IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "webp"})
# Do not treat explicit video/audio containers as carousel slides.
_MEDIA_EXTS = frozenset(
    {"mp4", "webm", "mkv", "m4a", "mp3", "opus", "aac", "ts", "flv", "mov", "avi"}
)


def _vcodec_is_absent_or_none(fmt: dict[str, Any]) -> bool:
    v = fmt.get("vcodec")
    if v is None:
        return True
    s = str(v).lower()
    if not s:
        return True
    return s in ("none", "null")


def _url_path_looks_like_image(url: str) -> bool:
    if not url.startswith("http"):
        return False
    try:
        path = urlparse(url).path.lower()
    except Exception:
        return False
    return path.endswith((".jpg", ".jpeg", ".png", ".webp"))


def formats_have_video(formats: list[dict[str, Any]]) -> bool:
    for fmt in formats:
        vcodec = fmt.get("vcodec")
        if vcodec and str(vcodec).lower() not in ("none", "null"):
            return True
    return False


def collect_image_only_formats(info: dict[str, Any]) -> list[dict[str, Any]]:
    """Formats that look like standalone images (without video codec)."""
    formats = info.get("formats") or []
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for fmt in formats:
        if not _vcodec_is_absent_or_none(fmt):
            continue
        ext = (fmt.get("ext") or "").lower()
        if ext == "jpeg":
            ext = "jpg"
        url = fmt.get("url")
        if not url or url in seen_urls:
            continue
        looks_image = ext in _IMAGE_EXTS or (
            not ext and _url_path_looks_like_image(str(url))
        )
        if not looks_image:
            continue
        if ext in _MEDIA_EXTS:
            continue
        seen_urls.add(url)
        out.append(fmt)
    return out
