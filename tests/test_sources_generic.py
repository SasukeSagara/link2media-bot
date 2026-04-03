"""Архитектурные проверки источников."""

from __future__ import annotations

from pathlib import Path


def test_generic_ytdlp_source_file_does_not_reference_tiktok_fallback() -> None:
    """Generic-путь не должен тянуть TikTok-адаптеры (ядро — ytdlp_core + build_video_meta)."""
    root = Path(__file__).resolve().parents[1]
    text = (root / "app" / "infrastructure" / "sources" / "generic.py").read_text(encoding="utf-8")
    assert "tiktok_fallback" not in text
