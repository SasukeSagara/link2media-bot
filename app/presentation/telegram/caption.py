"""Утилиты сборки caption для Telegram и доставка overflow / UX вокруг подписи."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from telegram import Message, MessageEntity, ReplyParameters
from telegram.error import TelegramError

from app.presentation.i18n import t

logger = logging.getLogger(__name__)

# Лимиты Bot API: подпись к медиа — 1024 UTF-16 code units; обычное сообщение — 4096.
_TELEGRAM_MEDIA_CAPTION_UTF16 = 1024
_TELEGRAM_MESSAGE_UTF16 = 4096

_URL_RE = re.compile(r"https?://[^\s<>\[\](){}\"']+")
_HASHTAG_RE = re.compile(r"(?<![\w#])#([^\s#]+)")
_MENTION_RE = re.compile(r"(?<![\w@])@([a-zA-Z0-9_]{1,32})\b")

# После закрытия блочного тега — перевод строки (как между абзацами в веб-разметке).
_HTML_BLOCK_CLOSE_NEWLINE = frozenset({
    "div",
    "section",
    "article",
    "blockquote",
    "main",
    "aside",
    "header",
    "footer",
    "nav",
    "figure",
    "figcaption",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "ul",
    "ol",
    "li",
    "dl",
    "dt",
    "dd",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "caption",
    "tr",
    "th",
    "td",
    "pre",
})


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _utf16_offset(text: str, char_index: int) -> int:
    return _utf16_len(text[:char_index])


def _utf16_cumulative(text: str) -> list[int]:
    """cum[i] = UTF-16 длина префикса text[:i]."""
    cum = [0]
    for ch in text:
        cum.append(cum[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return cum


def _entity_slice_for_chunk(
    e: MessageEntity,
    u0_c: int,
    u1_c: int,
) -> MessageEntity | None:
    u0_e, u1_e = e.offset, e.offset + e.length
    a, b = max(u0_e, u0_c), min(u1_e, u1_c)
    if a >= b:
        return None
    return MessageEntity(
        e.type,
        offset=a - u0_c,
        length=b - a,
        url=e.url,
        user=e.user,
        language=e.language,
        custom_emoji_id=e.custom_emoji_id,
        date_time_format=e.date_time_format,
        unix_time=e.unix_time,
    )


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


_HTML_TAG_RE = re.compile(r"<\s*[/a-zA-Z][a-zA-Z0-9]*")


def _looks_like_html(s: str) -> bool:
    return bool(_HTML_TAG_RE.search(s))


def _entity_utf16_range(e: MessageEntity) -> tuple[int, int]:
    """Интервал [u0, u1) в UTF-16 code units."""
    return (e.offset, e.offset + e.length)


def _ranges_overlap_u16(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return max(a[0], b[0]) < min(a[1], b[1])


def _merge_entities_no_utf16_overlap(
    primary: tuple[MessageEntity, ...],
    secondary: tuple[MessageEntity, ...],
    text: str,
) -> tuple[MessageEntity, ...]:
    """Добавляет secondary, если диапазон UTF-16 не пересекается с primary."""
    if not secondary:
        return primary
    prim_ranges = [_entity_utf16_range(e) for e in primary]
    out = list(primary)
    for e in secondary:
        er = _entity_utf16_range(e)
        if any(_ranges_overlap_u16(er, pr) for pr in prim_ranges):
            continue
        out.append(e)
        prim_ranges.append(er)
    out.sort(key=lambda x: (x.offset, x.length))
    return tuple(out)


class _CaptionHTMLEntityParser(HTMLParser):
    """Один проход: plain + MessageEntity (b/i/u/s/code/pre/a/br/p)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._stack: list[tuple[str, int, dict[str, str]]] = []
        self._ent: list[MessageEntity] = []

    def _cur_len(self) -> int:
        return sum(len(x) for x in self._parts)

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        t = tag.lower()
        if t in ("br", "br/"):
            self._parts.append("\n")
            return
        if t == "p":
            if self._parts and not str(self._parts[-1]).endswith("\n"):
                self._parts.append("\n")
            return
        ad: dict[str, str] = {}
        if attrs:
            for k, v in attrs:
                if v is not None:
                    ad[str(k).lower()] = str(v)
        self._stack.append((t, self._cur_len(), ad))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("br", "br/"):
            return
        if t == "p":
            self._parts.append("\n")
            return
        if not self._stack or self._stack[-1][0] != t:
            return
        open_tag, start, attrs = self._stack.pop()
        end = self._cur_len()
        if start < end:
            full = "".join(self._parts)
            sub = full[start:end]
            off = _utf16_offset(full, start)
            ln = _utf16_len(sub)
            if open_tag in ("b", "strong"):
                self._ent.append(MessageEntity(MessageEntity.BOLD, offset=off, length=ln))
            elif open_tag in ("i", "em"):
                self._ent.append(MessageEntity(MessageEntity.ITALIC, offset=off, length=ln))
            elif open_tag == "u":
                self._ent.append(MessageEntity(MessageEntity.UNDERLINE, offset=off, length=ln))
            elif open_tag in ("s", "strike", "del", "strikethrough"):
                self._ent.append(MessageEntity(MessageEntity.STRIKETHROUGH, offset=off, length=ln))
            elif open_tag == "code":
                self._ent.append(MessageEntity(MessageEntity.CODE, offset=off, length=ln))
            elif open_tag == "pre":
                self._ent.append(MessageEntity(MessageEntity.PRE, offset=off, length=ln))
            elif open_tag == "a":
                href = (attrs.get("href") or "").strip()
                if href.startswith("http://") or href.startswith("https://"):
                    self._ent.append(
                        MessageEntity(
                            MessageEntity.TEXT_LINK,
                            offset=off,
                            length=ln,
                            url=href,
                        )
                    )
        if open_tag in _HTML_BLOCK_CLOSE_NEWLINE:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)


def _html_to_plain_and_entities(html: str) -> tuple[str, tuple[MessageEntity, ...]]:
    p = _CaptionHTMLEntityParser()
    p.feed(html)
    p.close()
    plain = "".join(p._parts)
    ent = tuple(sorted(p._ent, key=lambda e: (e.offset, e.length)))
    return plain, ent


def caption_plain_and_entities(raw: str) -> tuple[str, tuple[MessageEntity, ...]]:
    """
    Plain-текст без HTML-тегов + сущности (жирный/курсив/ссылки из HTML, если были теги).
    Иначе — тот же текст и plain_text_entities (URL, #, @).
    """
    s = (raw or "").strip()
    if not s:
        return "", ()
    if _looks_like_html(s):
        try:
            plain, html_ent = _html_to_plain_and_entities(s)
            pe = plain_text_entities(plain)
            merged = _merge_entities_no_utf16_overlap(html_ent, pe, plain)
            return plain, merged
        except Exception:
            pass
    return s, plain_text_entities(s)


def _merge_entities(*groups: tuple[MessageEntity, ...]) -> tuple[MessageEntity, ...]:
    flat: list[MessageEntity] = []
    for g in groups:
        flat.extend(g)
    flat.sort(key=lambda e: (e.offset, e.length))
    return tuple(flat)


def _chunk_messages_with_entities(
    text: str,
    entities: tuple[MessageEntity, ...],
    *,
    max_utf16: int,
) -> tuple[tuple[str, tuple[MessageEntity, ...]], ...]:
    if not text:
        return ()
    cum = _utf16_cumulative(text)
    chunks: list[tuple[str, tuple[MessageEntity, ...]]] = []
    rest = text
    rest_start = 0
    while rest:
        head, tail = _utf16_truncate(rest, max_utf16)
        head_len = len(head)
        chunk_start = rest_start
        chunk_end = rest_start + head_len
        u0_c = cum[chunk_start]
        u1_c = cum[chunk_end]
        chunk_ents: list[MessageEntity] = []
        for e in entities:
            sliced = _entity_slice_for_chunk(e, u0_c, u1_c)
            if sliced is not None:
                chunk_ents.append(sliced)
        chunk_ents.sort(key=lambda x: (x.offset, x.length))
        chunks.append((head, tuple(chunk_ents)))
        rest = tail
        rest_start = chunk_end
    return tuple(chunks)


@dataclass(frozen=True)
class CaptionPayload:
    text: str | None
    entities: tuple[MessageEntity, ...] = ()
    continuation: tuple[tuple[str, tuple[MessageEntity, ...]], ...] = ()


def _caption_payload_truncated_for_inline(
    full_plain: str, *, media_max_utf16: int
) -> CaptionPayload:
    """Inline-результат: одна подпись к медиа, без отдельных reply — усечение с «…», без entities."""
    s = full_plain.strip()
    if not s:
        return CaptionPayload(text=None, entities=(), continuation=())
    ell = "…"
    ell_u = _utf16_len(ell)
    if _utf16_len(s) <= media_max_utf16:
        return CaptionPayload(text=s, entities=(), continuation=())
    head, _ = _utf16_truncate(s, media_max_utf16 - ell_u)
    out = (head + ell) if head else ell
    return CaptionPayload(text=out, entities=(), continuation=())


def build_caption_payload(
    *,
    base_caption: str | None,
    include_original_link: bool,
    original_url: str | None,
    link_text: str | None = None,
    locale: str = "en",
    media_max_utf16: int = _TELEGRAM_MEDIA_CAPTION_UTF16,
    continuation_max_utf16: int = _TELEGRAM_MESSAGE_UTF16,
    for_inline: bool = False,
) -> CaptionPayload:
    """
    Собирает подпись: форматирование plain text + опциональная ссылка на оригинал.

    Если текст целиком помещается в media_max_utf16 — кладём его в поле text (подпись к медиа).
    Если нет — подпись к медиа пустая (text=None), весь текст в continuation
    (отправлять отдельными сообщениями, reply на сообщение с контентом).
    Для длинного текста со ссылкой в continuation подставляем сам URL — его подхватит entity url.

    for_inline: для InlineQuery нельзя отправить continuation отдельными сообщениями — при переполнении
    подпись усечь до лимита медиа (форматирование и TEXT_LINK снимаются, чтобы не ломать смещения).
    """
    base = (base_caption or "").strip()
    url = (original_url or "").strip()
    want_link = include_original_link and (url.startswith("http://") or url.startswith("https://"))
    label = (link_text or "").strip() or t(locale, "original_link_text")
    sep = "\n\n" if base else ""

    if not base and not want_link:
        return CaptionPayload(text=None, entities=(), continuation=())

    if not want_link:
        full, ent = caption_plain_and_entities(base)
        if _utf16_len(full) <= media_max_utf16:
            return CaptionPayload(text=full, entities=ent, continuation=())
        if for_inline:
            return _caption_payload_truncated_for_inline(
                full, media_max_utf16=media_max_utf16
            )
        return CaptionPayload(
            text=None,
            entities=(),
            continuation=_chunk_messages_with_entities(
                full, ent, max_utf16=continuation_max_utf16
            ),
        )

    plain, ent_base = caption_plain_and_entities(base)
    full_with_label = f"{plain}{sep}{label}"
    link_ent = MessageEntity(
        MessageEntity.TEXT_LINK,
        offset=_utf16_offset(full_with_label, len(plain) + len(sep)),
        length=_utf16_len(label),
        url=url,
    )
    merged = _merge_entities(ent_base, (link_ent,))
    ent = _merge_entities_no_utf16_overlap(merged, plain_text_entities(full_with_label), full_with_label)

    if _utf16_len(full_with_label) <= media_max_utf16:
        return CaptionPayload(text=full_with_label, entities=ent, continuation=())

    full_for_messages = f"{plain}{sep}{url}"
    if for_inline:
        return _caption_payload_truncated_for_inline(
            full_for_messages, media_max_utf16=media_max_utf16
        )
    extra = plain_text_entities(full_for_messages)
    cont_ent = _merge_entities_no_utf16_overlap(ent_base, extra, full_for_messages)
    return CaptionPayload(
        text=None,
        entities=(),
        continuation=_chunk_messages_with_entities(
            full_for_messages, cont_ent, max_utf16=continuation_max_utf16
        ),
    )


def overflow_caption_separate_from_user_message(payload: CaptionPayload) -> bool:
    """Длинный текст уходит отдельными сообщениями — медиа без reply на сообщение со ссылкой."""
    return payload.text is None and bool(payload.continuation)


async def send_caption_reply_to(sent: Message, payload: CaptionPayload) -> None:
    """Продолжение подписи — ответом на сообщение с медиа (не на сообщение пользователя)."""
    if not payload.continuation:
        return
    logger.info(
        "caption overflow: %d reply chunk(s) → message_id=%s chat=%s",
        len(payload.continuation),
        sent.message_id,
        sent.chat_id,
    )
    reply_parameters = ReplyParameters(sent.message_id)
    for text, entities in payload.continuation:
        try:
            await sent.reply_text(
                text,
                entities=entities,
                reply_parameters=reply_parameters,
            )
        except TelegramError:
            logger.exception(
                "не удалось отправить chunk подписи (reply к message_id=%s)",
                sent.message_id,
            )


async def delete_user_link_message(msg: Message) -> None:
    """Убирает сообщение со ссылкой — в чате остаются только контент и подпись от бота."""
    try:
        await msg.delete()
    except TelegramError:
        logger.debug("не удалось удалить сообщение пользователя со ссылкой")
