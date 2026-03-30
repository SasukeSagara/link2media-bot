from telegram import MessageEntity

from app.presentation.telegram.caption import build_caption_payload, plain_text_entities


def test_build_caption_payload_with_original_link() -> None:
    payload = build_caption_payload(
        base_caption="Описание",
        include_original_link=True,
        original_url="https://example.com/video/1",
        link_text="Open original",
    )
    assert payload.text == "Описание\n\nOpen original"
    assert len(payload.entities) == 1
    entity = payload.entities[0]
    assert entity.url == "https://example.com/video/1"
    assert entity.offset == len("Описание\n\n")
    assert entity.length == len("Open original")


def test_build_caption_payload_skips_link_on_invalid_url() -> None:
    payload = build_caption_payload(
        base_caption="Описание",
        include_original_link=True,
        original_url="ftp://example.com/video/1",
        link_text="Open original",
    )
    assert payload.text == "Описание"
    assert payload.entities == ()


def test_build_caption_payload_long_text_continuation() -> None:
    body = "x" * 1500
    payload = build_caption_payload(
        base_caption=body,
        include_original_link=False,
        original_url="",
        link_text="",
    )
    assert payload.text is not None
    assert payload.continuation
    assert "".join(p[0] for p in payload.continuation) == body[len(payload.text) :]


def test_plain_text_entities_hashtag_and_url() -> None:
    text = "Смотри https://example.com/a #тест @user1"
    ent = plain_text_entities(text)
    types = {e.type for e in ent}
    assert MessageEntity.URL in types
    assert MessageEntity.HASHTAG in types
    assert MessageEntity.MENTION in types
