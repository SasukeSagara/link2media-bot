"""Доменные политики выбора формата результата скачивания."""

from __future__ import annotations

from typing import Any


def formats_have_video(formats: list[dict[str, Any]]) -> bool:
    for fmt in formats:
        vcodec = fmt.get("vcodec")
        if vcodec and str(vcodec).lower() not in ("none", "null"):
            return True
    return False


def collect_image_only_formats(info: dict[str, Any]) -> list[dict[str, Any]]:
    """Форматы, похожие на отдельные изображения (без видеокодека)."""
    formats = info.get("formats") or []
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for fmt in formats:
        ext = (fmt.get("ext") or "").lower()
        if ext not in ("jpg", "jpeg", "png", "webp"):
            continue
        vcodec = fmt.get("vcodec")
        if vcodec and str(vcodec).lower() not in ("none", "null"):
            continue
        url = fmt.get("url")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        out.append(fmt)
    return out
