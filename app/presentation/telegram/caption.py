"""Утилиты сборки caption для Telegram."""

from __future__ import annotations

from dataclasses import dataclass

from telegram import MessageEntity


@dataclass(frozen=True)
class CaptionPayload:
    text: str | None
    entities: tuple[MessageEntity, ...] = ()


def build_caption_payload(
    *,
    base_caption: str | None,
    include_original_link: bool,
    original_url: str | None,
    link_text: str,
    max_len: int = 1024,
) -> CaptionPayload:
    base = (base_caption or "").strip()
    if not include_original_link:
        return CaptionPayload(text=base or None, entities=())

    url = (original_url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return CaptionPayload(text=base or None, entities=())

    label = (link_text or "").strip() or "Перейти к оригиналу"
    sep = "\n\n" if base else ""
    candidate = f"{base}{sep}{label}"
    if len(candidate) > max_len:
        return CaptionPayload(text=base or None, entities=())

    offset = len(base) + len(sep)
    ent = MessageEntity(
        type=MessageEntity.TEXT_LINK,
        offset=offset,
        length=len(label),
        url=url,
    )
    return CaptionPayload(text=candidate, entities=(ent,))
