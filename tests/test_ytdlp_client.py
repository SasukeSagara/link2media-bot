from pathlib import Path
from typing import Any

from app.infrastructure.downloader import ytdlp_client


class _FakeYDL:
    last_opts: dict[str, Any] | None = None

    def __init__(self, opts):
        _FakeYDL.last_opts = opts

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def extract_info(self, url: str, download: bool):
        _ = (url, download)
        return None


def test_download_single_uses_progressive_format_without_ffmpeg(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ytdlp_client, "has_ffmpeg", lambda: False)
    monkeypatch.setattr(ytdlp_client.yt_dlp, "YoutubeDL", _FakeYDL)

    ytdlp_client.download_single_video_file("https://example.com/v", tmp_path, inline=False)

    assert isinstance(_FakeYDL.last_opts, dict)
    assert _FakeYDL.last_opts["format"] == "best[ext=mp4]/best"
    assert "merge_output_format" not in _FakeYDL.last_opts


def test_download_playlist_uses_merge_when_ffmpeg_present(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ytdlp_client, "has_ffmpeg", lambda: True)
    monkeypatch.setattr(ytdlp_client.yt_dlp, "YoutubeDL", _FakeYDL)

    ytdlp_client.download_playlist_files("https://example.com/pl", tmp_path, inline=False)

    assert isinstance(_FakeYDL.last_opts, dict)
    assert _FakeYDL.last_opts["merge_output_format"] == "mp4"
