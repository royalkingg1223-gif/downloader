"""End-to-end tests for convert + validate across all synthetic test clips and formats."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.convert import convert_media
from app.presets import PresetError, build_plan
from app.probe import probe_file
from app.validate import validate_output


@pytest.mark.parametrize(
    "clip_name,fmt,expected_mode",
    [
        ("vp9_opus.webm", "mp4", "transcode"),
        ("vp9_opus.webm", "mov", "transcode"),
        ("vp9_opus.webm", "mp3", "transcode"),
        ("vp9_opus.webm", "wav", "transcode"),
        ("vfr.mp4", "mp4", "transcode"),
        ("vfr.mp4", "mov", "transcode"),
        ("vfr.mp4", "mp3", "transcode"),
        ("vfr.mp4", "wav", "transcode"),
        ("ready.mp4", "mp4", "copy"),
        ("ready.mp4", "mov", "transcode"),
        ("ready.mp4", "mp3", "transcode"),
        ("ready.mp4", "wav", "transcode"),
        ("noaudio.mp4", "mp4", "copy"),
        ("noaudio.mp4", "mov", "transcode"),
        ("odd.mkv", "mp4", "transcode"),
        ("odd.mkv", "mov", "transcode"),
        ("odd.mkv", "mp3", "transcode"),
        ("odd.mkv", "wav", "transcode"),
        ("audio.m4a", "mp3", "transcode"),
        ("audio.m4a", "wav", "transcode"),
    ],
)
def test_pipeline_all_valid_combinations(
    clip_name: str,
    fmt: str,
    expected_mode: str,
    test_clips: dict[str, Path],
    tmp_path: Path,
    ffmpeg_bin: str,
    ffprobe_bin: str,
):
    src = test_clips[clip_name]
    info = probe_file(src, ffprobe_path=ffprobe_bin)
    plan = build_plan(info, fmt)
    assert plan.mode == expected_mode

    progress_updates: list[float] = []
    out_file = tmp_path / f"{src.stem}_out{plan.output_ext}"
    convert_media(
        input_path=src,
        output_path=out_file,
        plan=plan,
        duration=info.duration,
        on_progress=progress_updates.append,
        ffmpeg_path=ffmpeg_bin,
    )

    assert out_file.is_file()
    assert progress_updates
    assert progress_updates[-1] == pytest.approx(100.0)

    validation = validate_output(
        output_path=out_file,
        source_info=info,
        output_format=fmt,
        ffprobe_path=ffprobe_bin,
    )
    assert validation.passed is True, f"Failed checks: {[c for c in validation.checks if not c.passed]}"
    assert len(validation.checks) == 7
    assert all(c.passed for c in validation.checks)

    if fmt == "mp4" and info.has_video:
        assert validation.output_info is not None
        assert validation.output_info.width % 2 == 0
        assert validation.output_info.height % 2 == 0
        assert validation.output_info.pix_fmt == "yuv420p"


def test_noaudio_mp3_and_wav_error(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["noaudio.mp4"], ffprobe_path=ffprobe_bin)
    with pytest.raises(PresetError, match="no audio"):
        build_plan(info, "mp3")
    with pytest.raises(PresetError, match="no audio"):
        build_plan(info, "wav")


def test_audio_only_mp4_and_mov_error(test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["audio.m4a"], ffprobe_path=ffprobe_bin)
    with pytest.raises(PresetError, match="This file has no video. Choose MP3 or WAV."):
        build_plan(info, "mp4")
    with pytest.raises(PresetError, match="This file has no video. Choose MP3 or WAV."):
        build_plan(info, "mov")


def test_validate_catches_missing_file(tmp_path: Path, test_clips: dict[str, Path], ffprobe_bin: str):
    info = probe_file(test_clips["ready.mp4"], ffprobe_path=ffprobe_bin)
    validation = validate_output(tmp_path / "does_not_exist.mp4", info, "mp4", ffprobe_path=ffprobe_bin)
    assert validation.passed is False
    assert validation.checks[0].passed is False
