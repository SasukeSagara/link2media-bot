"""Подготовка видео для Telegram video note (ffmpeg)."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path


def build_video_note_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.videonote.mp4")


def prepare_video_note_sync(source_path: Path) -> Path | None:
    if shutil.which("ffmpeg") is None:
        return None
    out_path = build_video_note_path(source_path)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(source_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-vf",
        "crop='min(iw,ih)':'min(iw,ih)':'(iw-min(iw,ih))/2':'(ih-min(iw,ih))/2',scale=240:240",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if proc.returncode != 0 or not out_path.exists():
        return None
    return out_path


async def prepare_video_note(source_path: Path) -> Path | None:
    return await asyncio.to_thread(prepare_video_note_sync, source_path)
