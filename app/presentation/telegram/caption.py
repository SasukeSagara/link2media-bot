"""Утилиты сборки caption для Telegram."""

from __future__ import annotations

import re
from dataclasses import dataclass

from telegram import MessageEntity

# Лимиты Bot API: подпись к медиа — 1024 UTF-16 code units; обычное сообщение — 4096.
_TELEGRAM_MEDIA_CAPTION_UTF16 = 1024
_TELEGRAM_MESSAGE_UTF16 = 4096

_URL_RE = re.compile(r"https?://[^\s<>\[\](){}\"']+")
_HASHTAG_RE = re.compile(r"(?<![\w#])#([^\s#]+)")
_MENTION_RE = re.compile(r"(?<![\w@])@([a-zA-Z0-9_]{1,32})\b")


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _utf16_offset(text: str, char_index: int) -> int:
    return _utf16_len(text[:char_index])


def _utf16_truncate(s: str, max_utf16: int) -> tuple[str, str]:
    """Обрезка по границе кодовых единиц UTF-16 (не разрывает суррогатные пары)."""
    if _utf16_len(s) <= max_utf16:
        return s, ""
    out: list[str] = []
    used = 0
    for ch in s:
        need = 2 if ord(ch) > 0xFFFF else 1
        if used + need > max_utf16:
            break
        used += need
        out.append(ch)
    head = "".join(out)
    return head, s[len(head) :]


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    intervals = sorted(intervals)
    merged = [intervals[0]]
    for a, b in intervals[1:]:
        la, lb = merged[-1]
        if a <= lb:
            merged[-1] = (la, max(lb, b))
        else:
            merged.append((a, b))
    return merged


def _in_any_interval(pos: int, intervals: list[tuple[int, int]]) -> bool:
    for a, b in intervals:
        if a <= pos < b:
            return True
    return False


def plain_text_entities(text: str) -> tuple[MessageEntity, ...]:
    """Хэштеги, @упоминания и URL — как в plain text (Bot API: offset/length в UTF-16)."""
    if not text:
        return ()

    url_spans: list[tuple[int, int]] = []
    for m in _URL_RE.finditer(text):
        u = m.group(0)
        while u and u[-1] in ".,;:!?)":
            u = u[:-1]
        if not u:
            continue
        end = m.start() + len(u)
        url_spans.append((m.start(), end))

    url_spans = _merge_intervals(url_spans)
    entities: list[MessageEntity] = []

    for a, b in url_spans:
        sub = text[a:b]
        entities.append(
            MessageEntity(
                MessageEntity.URL,
                offset=_utf16_offset(text, a),
                length=_utf16_len(sub),
            )
        )

    for m in _HASHTAG_RE.finditer(text):
        if _in_any_interval(m.start(), url_spans):
            continue
        raw = m.group(0)
        entities.append(
            MessageEntity(
                MessageEntity.HASHTAG,
                offset=_utf16_offset(text, m.start()),
                length=_utf16_len(raw),
            )
        )

    for m in _MENTION_RE.finditer(text):
        if _in_any_interval(m.start(), url_spans):
            continue
        raw = m.group(0)
        entities.append(
            MessageEntity(
                MessageEntity.MENTION,
                offset=_utf16_offset(text, m.start()),
                length=_utf16_len(raw),
            )
        )

    entities.sort(key=lambda e: (e.offset, e.length))
    return tuple(entities)


def _merge_entities(*groups: tuple[MessageEntity, ...]) -> tuple[MessageEntity, ...]:
    flat: list[MessageEntity] = []
    for g in groups:
        flat.extend(g)
    flat.sort(key=lambda e: (e.offset, e.length))
    return tuple(flat)


def _chunk_plain_messages(
    text: str,
    *,
    max_utf16: int,
) -> tuple[tuple[str, tuple[MessageEntity, ...]], ...]:
    if not text:
        return ()
    chunks: list[tuple[str, tuple[MessageEntity, ...]]] = []
    rest = text
    while rest:
        head, tail = _utf16_truncate(rest, max_utf16)
        chunks.append((head, plain_text_entities(head)))
        rest = tail
    return tuple(chunks)


def _entities_fitting_prefix(
    entities: tuple[MessageEntity, ...], prefix_utf16_len: int
) -> tuple[MessageEntity, ...]:
    return tuple(e for e in entities if e.offset + e.length <= prefix_utf16_len)


@dataclass(frozen=True)
class CaptionPayload:
    text: str | None
    entities: tuple[MessageEntity, ...] = ()
    continuation: tuple[tuple[str, tuple[MessageEntity, ...]], ...] = ()


def build_caption_payload(
    *,
    base_caption: str | None,
    include_original_link: bool,
    original_url: str | None,
    link_text: str,
    media_max_utf16: int = _TELEGRAM_MEDIA_CAPTION_UTF16,
    continuation_max_utf16: int = _TELEGRAM_MESSAGE_UTF16,
) -> CaptionPayload:
    """
    Собирает подпись: форматирование plain text + опциональная ссылка на оригинал.
    Хвост, не помещающийся в media_max_utf16, уходит в continuation.
    """
    base = (base_caption or "").strip()
    url = (original_url or "").strip()
    want_link = include_original_link and (url.startswith("http://") or url.startswith("https://"))
    label = (link_text or "").strip() or "Перейти к оригиналу"
    sep = "\n\n" if base else ""

    if not base and not want_link:
        return CaptionPayload(text=None, entities=(), continuation=())

    if not want_link:
        full = base
        ent = plain_text_entities(full)
        if _utf16_len(full) <= media_max_utf16:
            return CaptionPayload(text=full, entities=ent, continuation=())
        head, tail = _utf16_truncate(full, media_max_utf16)
        hlen = _utf16_len(head)
        return CaptionPayload(
            text=head,
            entities=_entities_fitting_prefix(ent, hlen),
            continuation=_chunk_plain_messages(tail, max_utf16=continuation_max_utf16),
        )

    full = f"{base}{sep}{label}"
    link_ent = MessageEntity(
        type=MessageEntity.TEXT_LINK,
        offset=_utf16_offset(full, len(base) + len(sep)),
        length=_utf16_len(label),
        url=url,
    )
    ent = _merge_entities(plain_text_entities(full), (link_ent,))

    if _utf16_len(full) <= media_max_utf16:
        return CaptionPayload(text=full, entities=ent, continuation=())

    suffix = f"{sep}{label}"
    suflen = _utf16_len(suffix)
    room_for_base = max(0, media_max_utf16 - suflen)
    base_head, base_tail = _utf16_truncate(base, room_for_base)
    head = f"{base_head}{suffix}"
    head_plain = plain_text_entities(head)
    link_off = _utf16_offset(head, len(base_head) + len(sep))
    head_link = MessageEntity(
        type=MessageEntity.TEXT_LINK,
        offset=link_off,
        length=_utf16_len(label),
        url=url,
    )
    head_entities = _merge_entities(head_plain, (head_link,))

    if not base_tail:
        return CaptionPayload(text=head, entities=head_entities, continuation=())

    return CaptionPayload(
        text=head,
        entities=head_entities,
        continuation=_chunk_plain_messages(base_tail, max_utf16=continuation_max_utf16),
    )
