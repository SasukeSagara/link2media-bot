from app.presentation.telegram.caption import build_caption_payload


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
