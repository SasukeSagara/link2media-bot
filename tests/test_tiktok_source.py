"""TikTokSource logic without network."""

from pathlib import Path
from unittest.mock import patch

from app.domain.video_meta import VideoMeta
from app.infrastructure.sources import tiktok as tiktok_mod


def test_prefer_tiktok_carousel_downloads_ytdlp_wins(
    tmp_path: Path,
) -> None:
    html_p = tmp_path / "a.jpg"
    html_p.write_bytes(b"x")
    yp0 = tmp_path / "y0.jpg"
    yp1 = tmp_path / "y1.jpg"
    yp0.write_bytes(b"a")
    yp1.write_bytes(b"b")

    fake_info = {
        "formats": [
            {"url": "https://cdn/y0.jpg", "ext": "jpg", "vcodec": "none"},
            {"url": "https://cdn/y1.jpg", "ext": "jpg", "vcodec": "none"},
        ]
    }

    with (
        patch.object(tiktok_mod, "extract_info", return_value=fake_info),
        patch.object(
            tiktok_mod,
            "download_image_formats",
            return_value=[yp0, yp1],
        ),
    ):
        out = tiktok_mod._prefer_tiktok_carousel_downloads(
            [html_p],
            ytdlp_item_url="https://www.tiktok.com/@u/video/1",
            out_dir=tmp_path,
        )
    assert out == [yp0, yp1]


def test_prefer_tiktok_carousel_downloads_keeps_html_when_richer(
    tmp_path: Path,
) -> None:
    p1 = tmp_path / "a.jpg"
    p2 = tmp_path / "b.jpg"
    p1.write_bytes(b"1")
    p2.write_bytes(b"2")

    fake_info = {"formats": []}

    with patch.object(tiktok_mod, "extract_info", return_value=fake_info):
        out = tiktok_mod._prefer_tiktok_carousel_downloads(
            [p1, p2],
            ytdlp_item_url="https://www.tiktok.com/@u/video/1",
            out_dir=tmp_path,
        )
    assert len(out) == 2


def test_merge_parallel_carousel_ytdlp_wins_more_frames(tmp_path: Path) -> None:
    h1 = tmp_path / "h.jpg"
    h1.write_bytes(b"x")
    y0 = tmp_path / "y0.jpg"
    y1 = tmp_path / "y1.jpg"
    y0.write_bytes(b"a")
    y1.write_bytes(b"b")
    meta_h = VideoMeta(title="html")
    info_y = {"title": "yt", "description": "cap\nmore"}
    paths, meta = tiktok_mod._merge_parallel_carousel_branches(
        [h1], meta_h, [y0, y1], info_y
    )
    assert paths == [y0, y1]
    assert "yt" in meta.title or meta.caption


def test_merge_parallel_carousel_html_wins_when_equal_or_more(tmp_path: Path) -> None:
    p1 = tmp_path / "a.jpg"
    p2 = tmp_path / "b.jpg"
    p1.write_bytes(b"1")
    p2.write_bytes(b"2")
    meta_h = VideoMeta(title="from html")
    y0 = tmp_path / "y0.jpg"
    y0.write_bytes(b"y")
    info_y = {"title": "y"}
    paths, meta = tiktok_mod._merge_parallel_carousel_branches(
        [p1, p2], meta_h, [y0], info_y
    )
    assert paths == [p1, p2]
    assert meta.title == "from html"


def test_merge_parallel_carousel_only_ytdlp(tmp_path: Path) -> None:
    y0 = tmp_path / "y0.jpg"
    y0.write_bytes(b"y")
    info_y = {"title": "solo"}
    paths, meta = tiktok_mod._merge_parallel_carousel_branches(
        [], VideoMeta.fallback(), [y0], info_y
    )
    assert paths == [y0]
    assert meta.title


def test_merge_parallel_carousel_empty() -> None:
    paths, meta = tiktok_mod._merge_parallel_carousel_branches(
        [], VideoMeta(title="x"), [], None
    )
    assert paths == []
    assert meta.title == "Video"
