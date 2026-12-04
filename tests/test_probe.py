"""Tests for ffprobe inspection, VFR detection, and fps snapping."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.probe import ProbeError, detect_vfr, probe_file, snap_fps


def test_snap_fps_standard_rates():
    assert snap_fps("24000/1001") == "24000/1001"
    assert snap_fps("23976/1000") == "24000/1001"
    assert snap_fps("24/1") == "24/1"
    assert snap_fps("25/1") == "25/1"
    assert snap_fps("30000/1001") == "30000/1001"
    assert snap_fps("2997/100") == "30000/1001"
    assert snap_fps("30/1") == "30/1"
    assert snap_fps("50/1") == "50/1"
    assert snap_fps("60000/1001") == "60000/1001"
    assert snap_fps("60/1") == "60/1"


def test_snap_fps_tolerance_and_clamping():
    # Within 2% of 24000/1001 (~23.976)
    assert snap_fps("23600/1000") == "24000/1001"
    # Outside 2% of all standard rates -> rounded to nearest integer
    assert snap_fps("20/1") == "20/1"
    assert snap_fps("153/10") == "15/1"
    # Clamped 1..120
    assert snap_fps("1/2") == "1/1"
    assert snap_fps("240/1") == "120/1"


def test_detect_vfr():
    assert detect_vfr("30/1", "30/1") is False
    assert detect_vfr("30000/1001", "30000/1001") is False
    # 0.1% diff -> not VFR
    assert detect_vfr("30/1", "30000/1001") is False
    # > 0.5% diff -> VFR
    assert detect_vfr("30/1", "20/1") is True
    assert detect_vfr("0/0", "30/1") is True
    assert detect_vfr("30/1", "0/0") is True


def test_probe_vp9_opus(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["vp9_opus.webm"], ffprobe_path=ffprobe_bin)
    assert info.has_video is True
    assert info.has_audio is True
    assert info.video_codec == "vp9"
    assert info.audio_codec == "opus"
    assert info.sample_rate == 48000
    assert info.width == 1280
    assert info.height == 720
    assert info.duration == pytest.approx(5.0, abs=0.4)
    assert info.target_fps == "30/1"


def test_probe_vfr_detected(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["vfr.mp4"], ffprobe_path=ffprobe_bin)
    assert info.has_video is True
    assert info.has_audio is True
    assert info.is_vfr is True
    assert info.sample_rate == 44100


def test_probe_ready_mp4_is_cfr(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["ready.mp4"], ffprobe_path=ffprobe_bin)
    assert info.has_video is True
    assert info.has_audio is True
    assert info.video_codec == "h264"
    assert info.pix_fmt == "yuv420p"
    assert info.width == 1920
    assert info.height == 1080
    assert info.is_vfr is False
    assert info.target_fps == "25/1"
    assert info.audio_codec == "aac"
    assert info.sample_rate == 48000


def test_probe_noaudio(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["noaudio.mp4"], ffprobe_path=ffprobe_bin)
    assert info.has_video is True
    assert info.has_audio is False
    assert info.audio_codec is None
    assert info.sample_rate is None


def test_probe_odd_mkv(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["odd.mkv"], ffprobe_path=ffprobe_bin)
    assert info.has_video is True
    assert info.width == 1279
    assert info.height == 719
    assert info.pix_fmt == "yuv444p"


def test_probe_audio_only(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["audio.m4a"], ffprobe_path=ffprobe_bin)
    assert info.has_video is False
    assert info.has_audio is True
    assert info.audio_codec == "aac"
    assert info.sample_rate == 44100
    assert info.target_fps is None


def test_probe_ignores_attached_pic_cover_art(
    tmp_path: Path, test_clips: dict[str, Path], ffmpeg_bin: str, ffprobe_bin: str
):
    # Attach a synthetic PNG cover art stream to an audio file; must still report has_video=False
    cover = tmp_path / "cover.png"
    subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", "-frames:v", "1", str(cover)],
        check=True,
    )
    out_mp3 = tmp_path / "with_cover.mp3"
    subprocess.run(
        [
            ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(test_clips["audio.m4a"]),
            "-i", str(cover),
            "-map", "0:a:0", "-map", "1:v:0",
            "-c:a", "libmp3lame", "-b:a", "128k",
            "-c:v", "png", "-disposition:v:0", "attached_pic",
            str(out_mp3),
        ],
        check=True,
    )
    info = probe_file(out_mp3, ffprobe_path=ffprobe_bin)
    assert info.has_video is False
    assert info.has_audio is True
    assert info.audio_codec == "mp3"


def test_probe_missing_file_raises(tmp_path: Path, ffprobe_bin: str):
    with pytest.raises(ProbeError):
        probe_file(tmp_path / "missing.mp4", ffprobe_path=ffprobe_bin)
