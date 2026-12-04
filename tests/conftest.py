"""Pytest fixtures generating synthetic media clips via ffmpeg lavfi."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _find_ffmpeg() -> str:
    from app.config import load_settings
    path = load_settings().ffmpeg_path
    if not path:
        raise RuntimeError("ffmpeg binary not found on PATH or FFMPEG_PATH")
    return path


def _find_ffprobe() -> str:
    from app.config import load_settings
    path = load_settings().ffprobe_path
    if not path:
        raise RuntimeError("ffprobe binary not found on PATH or FFPROBE_PATH")
    return path


def _run_ffmpeg(ffmpeg: str, args: list[str], out_path: Path) -> Path:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *args, str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed for {out_path.name}: {proc.stderr}")
    return out_path


@pytest.fixture(scope="session")
def ffmpeg_bin() -> str:
    return _find_ffmpeg()


@pytest.fixture(scope="session")
def ffprobe_bin() -> str:
    return _find_ffprobe()


@pytest.fixture(scope="session")
def test_clips(tmp_path_factory: pytest.TempPathFactory, ffmpeg_bin: str) -> dict[str, Path]:
    """Generate the 6 synthetic test clips defined in the spec into a session temp dir."""
    clips_dir = tmp_path_factory.mktemp("synthetic_clips")

    # 1. vp9_opus.webm — 1280x720, 30 fps, VP9 + Opus 48k, 5 s
    vp9_opus = _run_ffmpeg(
        ffmpeg_bin,
        [
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=5",
            "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-crf", "35", "-b:v", "0",
            "-c:a", "libopus", "-ar", "48000",
        ],
        clips_dir / "vp9_opus.webm",
    )

    # 2. vfr.mp4 — H.264 with variable frame rate (drop frames with select + -fps_mode vfr), AAC 44.1k
    vfr_mp4 = _run_ffmpeg(
        ffmpeg_bin,
        [
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=5",
            "-vf", "select='not(mod(n,3))'",
            "-fps_mode", "vfr",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "44100",
        ],
        clips_dir / "vfr.mp4",
    )

    # 3. ready.mp4 — H.264 yuv420p 1920x1080 25 fps CFR + AAC 48k -> stream copy candidate
    ready_mp4 = _run_ffmpeg(
        ffmpeg_bin,
        [
            "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=25:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-fps_mode", "cfr", "-r", "25",
            "-c:a", "aac", "-ar", "48000",
        ],
        clips_dir / "ready.mp4",
    )

    # 4. noaudio.mp4 — video only
    noaudio_mp4 = _run_ffmpeg(
        ffmpeg_bin,
        [
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-an",
        ],
        clips_dir / "noaudio.mp4",
    )

    # 5. odd.mkv — 1279x719, H.264 yuv444p
    odd_mkv = _run_ffmpeg(
        ffmpeg_bin,
        [
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
            "-vf", "format=yuv444p,crop=1279:719:0:0",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "48000",
        ],
        clips_dir / "odd.mkv",
    )

    # 6. audio.m4a — AAC 44.1k, no video
    audio_m4a = _run_ffmpeg(
        ffmpeg_bin,
        [
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=3",
            "-vn",
            "-c:a", "aac", "-ar", "44100",
        ],
        clips_dir / "audio.m4a",
    )

    return {
        "vp9_opus.webm": vp9_opus,
        "vfr.mp4": vfr_mp4,
        "ready.mp4": ready_mp4,
        "noaudio.mp4": noaudio_mp4,
        "odd.mkv": odd_mkv,
        "audio.m4a": audio_m4a,
    }
