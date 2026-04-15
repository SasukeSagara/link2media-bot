from telegram import MessageEntity

from app.presentation.telegram.caption import (
    _TELEGRAM_MEDIA_CAPTION_UTF16,
    _utf16_len,
    build_caption_payload,
    caption_plain_and_entities,
    plain_text_entities,
)


def test_build_caption_payload_empty_link_text_uses_i18n() -> None:
    payload = build_caption_payload(
        base_caption="X",
        include_original_link=True,
        original_url="https://example.com/v",
        link_text="",
        locale="en",
    )
    assert payload.text is not None
    assert "Open original" in payload.text


def test_build_caption_payload_with_original_link() -> None:
    payload = build_caption_payload(
        base_caption="Description",
        include_original_link=True,
        original_url="https://example.com/video/1",
        link_text="Open original",
    )
    assert payload.text == "Description\n\nOpen original"
    assert len(payload.entities) == 1
    entity = payload.entities[0]
    assert entity.url == "https://example.com/video/1"
    assert entity.offset == len("Description\n\n")
    assert entity.length == len("Open original")


def test_build_caption_payload_skips_link_on_invalid_url() -> None:
    payload = build_caption_payload(
        base_caption="Description",
        include_original_link=True,
        original_url="ftp://example.com/video/1",
        link_text="Open original",
    )
    assert payload.text == "Description"
    assert payload.entities == ()


def test_build_caption_payload_long_text_continuation() -> None:
    body = "x" * 1500
    payload = build_caption_payload(
        base_caption=body,
        include_original_link=False,
        original_url="",
        link_text="",
    )
    assert payload.text is None
    assert payload.continuation
    assert "".join(p[0] for p in payload.continuation) == body


def test_build_caption_payload_for_inline_truncates_long_base() -> None:
    body = "x" * 1500
    payload = build_caption_payload(
        base_caption=body,
        include_original_link=False,
        original_url="",
        link_text="",
        for_inline=True,
    )
    assert payload.text is not None
    assert payload.text.endswith("…")
    assert not payload.continuation
    assert _utf16_len(payload.text) <= _TELEGRAM_MEDIA_CAPTION_UTF16


def test_build_caption_payload_for_inline_truncates_long_with_link() -> None:
    url = "https://example.com/" + "a" * 800
    body = "y" * 600
    payload = build_caption_payload(
        base_caption=body,
        include_original_link=True,
        original_url=url,
        link_text="Open",
        for_inline=True,
    )
    assert payload.text is not None
    assert not payload.continuation
    assert _utf16_len(payload.text) <= _TELEGRAM_MEDIA_CAPTION_UTF16


def test_caption_plain_and_entities_html_bold() -> None:
    plain, ent = caption_plain_and_entities("<b>Hi</b> there")
    assert plain == "Hi there"
    assert len(ent) == 1
    assert ent[0].type == MessageEntity.BOLD
    assert ent[0].offset == 0
    assert ent[0].length == 2


def test_caption_plain_and_entities_html_link() -> None:
    plain, ent = caption_plain_and_entities(
        'See <a href="https://example.com/x">here</a> now'
    )
    assert plain == "See here now"
    assert any(
        e.type == MessageEntity.TEXT_LINK and e.url == "https://example.com/x"
        for e in ent
    )


def test_caption_plain_and_entities_html_block_div_newlines() -> None:
    plain, _ = caption_plain_and_entities("<div>line1</div><div>line2</div>")
    assert "line1" in plain and "line2" in plain
    assert "\n" in plain
    assert "line1line2" not in plain


def test_build_caption_payload_html_in_base() -> None:
    payload = build_caption_payload(
        base_caption="<b>Bold</b> text",
        include_original_link=False,
        original_url="",
        link_text="",
    )
    assert payload.text == "Bold text"
    types = {e.type for e in payload.entities}
    assert MessageEntity.BOLD in types


def test_plain_text_entities_hashtag_and_url() -> None:
    text = "See https://example.com/a #tag @user1"
    ent = plain_text_entities(text)
    types = {e.type for e in ent}
    assert MessageEntity.URL in types
    assert MessageEntity.HASHTAG in types
    assert MessageEntity.MENTION in types
