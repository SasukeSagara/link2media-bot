"""Метаданные видео из ответа yt-dlp (универсально для разных сайтов)."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any

_GENERIC_TIKTOK_TITLE = re.compile(r"^TikTok\s+video\s+#\d+\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class VideoMeta:
    title: str
    description: str | None = None
    caption: str | None = None

    @staticmethod
    def fallback() -> VideoMeta:
        return VideoMeta(title="Video", description=None, caption=None)


def _truncate(s: str, max_len: int) -> str:
    s = s.strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip() + "…"


def _format_duration(seconds: Any) -> str | None:
    if seconds is None:
        return None
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return None
    if s < 0:
        return None
    m, sec = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m}:{sec:02d}"


def _is_generic_tiktok_title(title: str) -> bool:
    t = title.strip()
    if not t:
        return True
    return bool(_GENERIC_TIKTOK_TITLE.match(t))


def _normalize_caption_text(raw: Any) -> str:
    if raw is None:
        return ""
    text = html.unescape(str(raw))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u2028", "\n").replace("\u2029", "\n")
    if "\\n" in text or "\\r" in text:
        text = text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\r", "\n")
    if "\\u2028" in text or "\\u2029" in text:
        text = text.replace("\\u2028", "\n").replace("\\u2029", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


_CAPTION_MAX_RAW = 16000

# TikTok (и др.) часто отдают длинное описание одной строкой; в клиенте пункты визуально с новой строки.
_NUMERIC_LIST_AFTER_PUNCT = re.compile(
    r"(\.\.\.|[\.\!\?\u2026\u2024])\s+"
    r"((?:[1-9]|1[0-9])\s+[А-ЯЁA-Z\u0410-\u042fA-Z])"
)
_NUMERIC_LIST_AFTER_PUNCT_EMOJI = re.compile(
    r"(\.\.\.|[\.\!\?\u2026\u2024])\s+"
    r"([\u0031-\u0039]\uFE0F?\u20E3)"
)


def _restore_newlines_for_numbered_lists(t: str) -> str:
    """Вставляет \\n перед следующим пунктом списка «… . ! ? …» + пробел + «N заглавная…» или emoji-номер."""
    if len(t) < 80:
        return t
    t = _NUMERIC_LIST_AFTER_PUNCT.sub(r"\1\n\2", t)
    t = _NUMERIC_LIST_AFTER_PUNCT_EMOJI.sub(r"\1\n\2", t)
    return t


# Чеклисты и CTA в TikTok часто приходят одной строкой из JSON (без \\n).
_TIKTOK_CHECK_BULLET_RE = re.compile(r"(?<!\n)\s+(?=[✔✅]\ufe0f?(?:\s|$))")
_TIKTOK_Q_FINGER_RE = re.compile(r"\?\s*([👇⬇️🔽🔻])\s+", re.UNICODE)
_TIKTOK_FINGER_COMMENT_RE = re.compile(r"([👇⬇️🔽🔻])\s+(Comment\b)", re.IGNORECASE | re.UNICODE)
_TIKTOK_ENVELOPE_CTA_RE = re.compile(r"([!?.])\s+(📩|[\U0001f4e8-\U0001f4ef])", re.UNICODE)


def _restore_tiktok_flat_caption(t: str) -> str:
    """Восстанавливает типичные абзацы, если API отдал описание без переносов."""
    if len(t) < 50:
        return t
    if t.count("\n") >= 2:
        return t
    out = t
    out = _TIKTOK_CHECK_BULLET_RE.sub("\n", out)
    out = _TIKTOK_Q_FINGER_RE.sub(r"?\n\1\n", out)
    out = _TIKTOK_FINGER_COMMENT_RE.sub(r"\1\n\2", out)
    out = _TIKTOK_ENVELOPE_CTA_RE.sub(r"\1\n\2", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out


def _finalize_caption_text(text: str, *, max_len: int = _CAPTION_MAX_RAW) -> str:
    """Нормализует текст подписи; лимит — защита от аномально длинных ответов API (не лимит Telegram)."""
    t = text.strip()
    if not t:
        return ""
    t = re.sub(r"(?<!\n)\s+(?=(?:#\w+[\s]*){2,}$)", "\n", t)
    t = _restore_newlines_for_numbered_lists(t)
    t = _restore_tiktok_flat_caption(t)
    if len(t) <= max_len:
        return t
    cut = t[: max_len - 1].rstrip()
    pivot = max(cut.rfind("\n"), cut.rfind(" "))
    if pivot >= max_len - 120:
        cut = cut[:pivot].rstrip()
    return cut + "…"


def build_video_meta(info: dict[str, Any]) -> VideoMeta:
    uploader = (info.get("uploader") or info.get("creator") or "").strip()
    desc_raw = _normalize_caption_text(info.get("description"))
    desc = desc_raw.strip()
    title_raw = (info.get("title") or "").strip()
    duration = info.get("duration")
    track = (info.get("track") or "").strip()
    artist = (info.get("artist") or "").strip()

    first_line = desc.split("\n", 1)[0].strip() if desc else ""

    if first_line and not first_line.startswith("http"):
        title = _truncate(first_line, 120)
    elif title_raw and not _is_generic_tiktok_title(title_raw):
        title = _truncate(title_raw, 120)
    elif uploader:
        title = _truncate(uploader if uploader.startswith("@") else f"@{uploader}", 120)
    elif title_raw:
        title = _truncate(title_raw, 120)
    else:
        title = "Video"

    parts: list[str] = []
    dur = _format_duration(duration)
    if dur:
        parts.append(dur)
    if uploader:
        display_u = uploader if uploader.startswith("@") else f"@{uploader}"
        if display_u not in title and uploader.replace("@", "") not in title:
            parts.append(display_u)
    music = " — ".join(x for x in (artist, track) if x)
    if music:
        parts.append(_truncate(music, 100))
    if desc and "\n" in desc:
        rest = desc.split("\n", 1)[1].strip()
        if rest and rest not in title:
            parts.append(_truncate(rest, 120))
    description: str | None = " · ".join(parts) if parts else None
    if description and len(description) > 512:
        description = description[:509] + "..."

    caption: str | None = None
    if desc_raw.strip():
        caption = _finalize_caption_text(desc_raw)
    elif uploader and title_raw and not _is_generic_tiktok_title(title_raw):
        caption = _finalize_caption_text(f"{uploader}\n{title_raw}")
    elif uploader:
        caption = _finalize_caption_text(uploader)
    return VideoMeta(title=title or "Video", description=description, caption=caption)
