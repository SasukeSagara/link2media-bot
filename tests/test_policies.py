from app.domain.policies import collect_image_only_formats, formats_have_video


def test_formats_have_video_detects_vcodec() -> None:
    assert formats_have_video([{"vcodec": "h264"}]) is True
    assert formats_have_video([{"vcodec": "none"}]) is False


def test_collect_image_only_formats_filters_non_images() -> None:
    info = {
        "formats": [
            {"ext": "jpg", "vcodec": "none", "url": "https://x/1.jpg"},
            {"ext": "mp4", "vcodec": "h264", "url": "https://x/1.mp4"},
            {"ext": "png", "vcodec": "none", "url": "https://x/2.png"},
        ]
    }
    out = collect_image_only_formats(info)
    assert len(out) == 2
