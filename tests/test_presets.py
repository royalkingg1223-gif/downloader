"""Tests for preset selection (copy vs transcode) and ffmpeg argument generation."""

from __future__ import annotations

import pytest

from app.presets import PresetError, build_plan
from app.probe import MediaInfo


def _make_info(**overrides) -> MediaInfo:
    defaults = dict(
        path="input.mp4",
        container="mov,mp4,m4a,3gp,3g2,mj2",
        duration=10.0,
        has_video=True,
        has_audio=True,
        video_codec="h264",
        video_profile="High",
        pix_fmt="yuv420p",
        width=1920,
        height=1080,
        r_frame_rate="25/1",
        avg_frame_rate="25/1",
        color_transfer=None,
        rotation=None,
        video_start_time=0.0,
        video_stream_index=0,
        audio_codec="aac",
        sample_rate=48000,
        channels=2,
        audio_start_time=0.0,
        audio_stream_index=1,
        is_vfr=False,
        target_fps="25/1",
    )
    defaults.update(overrides)
    return MediaInfo(**defaults)


def test_mp4_ready_uses_stream_copy():
    info = _make_info()
    plan = build_plan(info, "mp4")
    assert plan.mode == "copy"
    assert plan.output_ext == ".mp4"
    args = plan.ffmpeg_args
    assert args[args.index("-c:v") + 1] == "copy"
    assert args[args.index("-c:a") + 1] == "copy"
    assert plan.video_action == "copy" and plan.audio_action == "copy"
    assert "-movflags" in plan.ffmpeg_args
    assert "+faststart" in plan.ffmpeg_args
    assert "No re-encode needed" in plan.fixes


def test_mp4_ready_without_audio_uses_stream_copy_and_reports():
    info = _make_info(has_audio=False, audio_codec=None, sample_rate=None, channels=None, audio_stream_index=None)
    plan = build_plan(info, "mp4")
    assert plan.mode == "copy"
    assert "-an" in plan.ffmpeg_args
    assert "No re-encode needed" in plan.fixes
    assert "Source has no audio" in plan.fixes


def test_mp4_transcodes_on_vfr():
    info = _make_info(is_vfr=True, avg_frame_rate="30000/1001", target_fps="30000/1001")
    plan = build_plan(info, "mp4")
    assert plan.mode == "transcode"
    assert "libx264" in plan.ffmpeg_args
    assert "cfr" in plan.ffmpeg_args
    assert "30000/1001" in plan.ffmpeg_args
    assert any("Variable frame rate" in f and "29.97" in f for f in plan.fixes)


def test_mp4_transcodes_on_vp9_opus():
    info = _make_info(
        video_codec="vp9",
        audio_codec="opus",
        sample_rate=48000,
        target_fps="30/1",
    )
    plan = build_plan(info, "mp4")
    assert plan.mode == "transcode"
    assert "libx264" in plan.ffmpeg_args
    assert "aac" in plan.ffmpeg_args
    assert any("VP9" in f and "H.264" in f for f in plan.fixes)
    assert any("Opus" in f and "AAC" in f for f in plan.fixes)


def test_mp4_44100_audio_copies_video_and_encodes_audio_only():
    info = _make_info(sample_rate=44100)
    plan = build_plan(info, "mp4")
    assert plan.mode == "copy"
    assert plan.video_action == "copy"
    assert plan.audio_action == "encode"
    assert "libx264" not in plan.ffmpeg_args
    assert any("44.1 kHz" in f and "48 kHz" in f for f in plan.fixes)


def test_mp4_transcodes_on_odd_dimensions_and_yuv444p():
    info = _make_info(width=1279, height=719, pix_fmt="yuv444p")
    plan = build_plan(info, "mp4")
    assert plan.mode == "transcode"
    vf = plan.ffmpeg_args[plan.ffmpeg_args.index("-vf") + 1]
    assert "scale=1278:718" in vf
    assert any("1279×719" in f and "1278×718" in f for f in plan.fixes)
    assert any("yuv444p" in f and "yuv420p" in f for f in plan.fixes)


def test_mov_always_transcodes_to_prores():
    info = _make_info()
    plan = build_plan(info, "mov")
    assert plan.mode == "transcode"
    assert plan.output_ext == ".mov"
    # prores_aw: same ProRes 422 (apcn), measured 5.7x faster than prores_ks at 1080p30
    assert "prores_aw" in plan.ffmpeg_args
    assert "prores_ks" not in plan.ffmpeg_args
    assert "apl0" in plan.ffmpeg_args
    assert "yuv422p10le" in plan.ffmpeg_args
    assert "pcm_s24le" in plan.ffmpeg_args


def test_mp3_and_wav_audio_only_plans():
    info = _make_info(has_video=False, video_codec=None, width=None, height=None, pix_fmt=None, target_fps=None, video_stream_index=None, audio_stream_index=0)
    mp3_plan = build_plan(info, "mp3")
    assert mp3_plan.output_ext == ".mp3"
    assert "-vn" in mp3_plan.ffmpeg_args
    assert "libmp3lame" in mp3_plan.ffmpeg_args
    assert "320k" in mp3_plan.ffmpeg_args
    assert "48000" in mp3_plan.ffmpeg_args

    wav_plan = build_plan(info, "wav")
    assert wav_plan.output_ext == ".wav"
    assert "-vn" in wav_plan.ffmpeg_args
    assert "pcm_s24le" in wav_plan.ffmpeg_args
    assert "48000" in wav_plan.ffmpeg_args


def test_missing_stream_errors():
    no_audio = _make_info(has_audio=False, audio_codec=None, sample_rate=None, audio_stream_index=None)
    with pytest.raises(PresetError, match="no audio"):
        build_plan(no_audio, "mp3")
    with pytest.raises(PresetError, match="no audio"):
        build_plan(no_audio, "wav")

    no_video = _make_info(has_video=False, video_codec=None, width=None, height=None, pix_fmt=None, target_fps=None, video_stream_index=None, audio_stream_index=0)
    with pytest.raises(PresetError, match="This file has no video. Choose MP3 or WAV."):
        build_plan(no_video, "mp4")
    with pytest.raises(PresetError, match="This file has no video. Choose MP3 or WAV."):
        build_plan(no_video, "mov")
