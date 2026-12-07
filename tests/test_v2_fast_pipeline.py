"""v2: quality cap, per-stream copy decisions, encoder choice, HDR, cancel, cookies, errors."""

from __future__ import annotations

import asyncio
import tempfile
import threading
import time
from pathlib import Path

import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient

from app import acquire
from app.acquire import (
    cookies_allowed_for,
    RATE_LIMIT_MESSAGE,
    _YtdlpLogger,
    build_ydl_opts,
    friendly_ytdlp_error,
    select_formats,
)
from app.config import load_settings
from app.convert import ConvertCancelled, convert_media
from app.encoders import LIBX264, NVENC, _hint_from_failure, detect_encoder
from app.jobs import JobManager, estimate_output_bytes
from app.main import create_app
from app.presets import PresetError, build_plan, parse_quality, target_size
from app.probe import MediaInfo, probe_file
from app.validate import validate_output

from tests.conftest import _run_ffmpeg


def _info(**overrides) -> MediaInfo:
    base = dict(
        path="in.mkv", container="matroska,webm", duration=60.0, has_video=True, has_audio=True,
        video_codec="h264", video_profile="High", pix_fmt="yuv420p", width=1920, height=1080,
        r_frame_rate="25/1", avg_frame_rate="25/1", color_transfer="bt709", rotation=None,
        video_start_time=0.0, video_stream_index=0, audio_codec="aac", sample_rate=48000,
        channels=2, audio_start_time=0.0, audio_stream_index=1, is_vfr=False, target_fps="25/1",
    )
    base.update(overrides)
    return MediaInfo(**base)


def _vf(plan) -> str:
    return plan.ffmpeg_args[plan.ffmpeg_args.index("-vf") + 1]


# --- quality / sizing -------------------------------------------------------------------

def test_parse_quality_aliases():
    assert parse_quality(None) == "1080"
    assert parse_quality("1080p") == "1080"
    assert parse_quality("4K") == "2160"
    assert parse_quality("original") == "source"
    with pytest.raises(PresetError):
        parse_quality("999")


def test_8k_source_capped_to_1080_is_resized_and_encoded():
    """The Berlin bug: 8K download re-encoded at 8K. Now it is capped."""
    plan = build_plan(_info(video_codec="av1", width=7680, height=4320), "mp4", quality="1080")
    assert plan.video_action == "encode"
    assert "scale=1920:1080:flags=lanczos" in _vf(plan)
    assert (plan.out_width, plan.out_height) == (1920, 1080)
    assert any("7680×4320" in f and "1920×1080" in f for f in plan.fixes)


def test_h264_above_cap_is_not_copied():
    plan = build_plan(_info(width=3840, height=2160), "mp4", quality="1080")
    assert plan.video_action == "encode"


def test_h264_within_cap_is_copied_even_when_quality_is_higher():
    plan = build_plan(_info(width=1280, height=720), "mp4", quality="2160")
    assert plan.video_action == "copy"
    assert (plan.out_width, plan.out_height) == (1280, 720)


def test_vertical_video_cap_applies_to_short_side():
    assert target_size(_info(width=1080, height=1920), 720) == (720, 1280)
    assert target_size(_info(width=1080, height=1920), 1080) == (1080, 1920)


def test_rotated_phone_video_uses_display_size_and_encodes():
    info = _info(width=1920, height=1080, rotation=-90)
    assert target_size(info, None) == (1080, 1920)
    plan = build_plan(info, "mp4", quality="source")
    assert plan.video_action == "encode"
    assert any("Rotation" in f for f in plan.fixes)


def test_hdr_source_is_tonemapped_and_tagged_bt709():
    plan = build_plan(_info(color_transfer="arib-std-b67"), "mp4")
    assert plan.video_action == "encode"
    assert "tonemap=hable" in _vf(plan)
    assert "-color_trc" in plan.ffmpeg_args


def test_sdr_encode_does_not_retag_colors():
    plan = build_plan(_info(video_codec="vp9"), "mp4")
    assert "-color_trc" not in plan.ffmpeg_args


def test_encode_uses_one_second_gop_for_smooth_scrubbing():
    plan = build_plan(_info(video_codec="vp9", target_fps="30000/1001"), "mp4")
    assert plan.ffmpeg_args[plan.ffmpeg_args.index("-g") + 1] == "30"


# --- encoder choice ------------------------------------------------------------------------

def test_gpu_encoder_used_when_given():
    plan = build_plan(_info(video_codec="vp9"), "mp4", encoder=NVENC)
    assert "h264_nvenc" in plan.ffmpeg_args
    assert plan.encoder_label == NVENC.label


def test_gpu_encoder_falls_back_to_x264_above_4096():
    plan = build_plan(_info(video_codec="av1", width=7680, height=4320), "mp4",
                      quality="source", encoder=NVENC)
    assert "libx264" in plan.ffmpeg_args


def test_detect_encoder_forced_libx264_and_missing_ffmpeg():
    assert detect_encoder(None).encoder is LIBX264
    assert detect_encoder("ffmpeg", "libx264").encoder is LIBX264


def test_detect_encoder_auto_returns_a_working_encoder(ffmpeg_bin: str):
    status = detect_encoder(ffmpeg_bin, "auto")
    assert status.encoder.name in {"libx264", "h264_nvenc", "h264_qsv", "h264_amf", "h264_videotoolbox"}


@pytest.mark.parametrize("fmt", ["mp4", "mov", "mp3", "wav"])
def test_media_jobs_that_do_not_encode_h264_skip_encoder_detection(
    fmt, test_clips, tmp_path, monkeypatch,
):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    manager = JobManager(load_settings())
    jid, folder = manager.create_job_dir()
    source = folder / "source.mp4"
    source.write_bytes(test_clips["ready.mp4"].read_bytes())

    def fail_encoder_lookup():
        raise AssertionError("This conversion does not need an H.264 encoder")

    monkeypatch.setattr(manager.encoders, "get", fail_encoder_lookup)
    try:
        manager.submit_upload_job(jid, folder, fmt, source, "clip")
    finally:
        manager._executor.shutdown(wait=True)

    state = manager.get_job_snapshot(jid)
    assert state["status"] == "done", state
    assert state["report"]["checks_passed"] == state["report"]["checks_total"] == 8
    assert not source.exists()


def test_nvidia_driver_hint():
    assert "NVIDIA driver" in _hint_from_failure(
        "Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0"
    )
    assert _hint_from_failure("something else") is None


# --- download selection / cookies / errors ----------------------------------------------

def test_audio_formats_download_audio_only():
    fmt, _ = select_formats("mp3", 1080)
    assert fmt == "ba/b"


def test_save_upload_copies_spooled_file_in_one_worker(tmp_path, monkeypatch):
    contents = b"x" * (2 * acquire.CHUNK_SIZE + 1)
    calls = []
    run_in_threadpool = acquire.run_in_threadpool

    async def capture_dispatch(func, *args):
        calls.append(func)
        return await run_in_threadpool(func, *args)

    monkeypatch.setattr(acquire, "run_in_threadpool", capture_dispatch)
    with tempfile.SpooledTemporaryFile(max_size=1, dir=tmp_path) as source:
        source.write(contents)
        source.seek(0)
        upload = UploadFile(source, filename="example.mp4")
        acquired = asyncio.run(acquire.save_upload(upload, tmp_path, len(contents)))
        assert source.closed

    assert acquired.source_path.read_bytes() == contents
    assert len(calls) == 1


def test_save_upload_bounds_stream_when_size_is_unknown(tmp_path):
    with tempfile.SpooledTemporaryFile(max_size=1, dir=tmp_path) as source:
        source.write(b"abcd")
        source.seek(0)
        upload = UploadFile(source, filename="example.mp4")
        with pytest.raises(acquire.UploadTooLargeError):
            asyncio.run(acquire.save_upload(upload, tmp_path, 3))
        assert source.closed

    assert not (tmp_path / "source.mp4").exists()


def test_video_formats_prefer_capped_res_then_h264():
    fmt, sort = select_formats("mp4", 1080)
    assert sort[0] == "res:1080"
    assert sort.index("vcodec:h264") > sort.index("fps")
    assert "dynamic_range=SDR" in fmt
    assert select_formats("mp4", None)[1][0] == "res"


def _settings(monkeypatch, **env):
    for key in ("YTDLP_COOKIES_FILE", "YTDLP_COOKIES_BROWSER"):
        monkeypatch.delenv(key, raising=False)
    for key, val in env.items():
        monkeypatch.setenv(key, val)
    return load_settings()


def test_cookies_file_option(monkeypatch, tmp_path: Path):
    cookie = tmp_path / "c.txt"
    cookie.write_text("# Netscape HTTP Cookie File\n")
    s = _settings(monkeypatch, YTDLP_COOKIES_FILE=str(cookie))
    opts = build_ydl_opts(s, tmp_path, "mp4", 1080, None, _YtdlpLogger(), url="https://www.youtube.com/watch?v=x")
    assert opts["cookiefile"] == str(cookie)
    assert "cookiesfrombrowser" not in opts
    assert s.cookies_mode == "file"


def test_cookies_browser_option(monkeypatch, tmp_path: Path):
    s = _settings(monkeypatch, YTDLP_COOKIES_BROWSER="chrome:Profile 1")
    opts = build_ydl_opts(s, tmp_path, "mp4", 1080, None, _YtdlpLogger(), url="https://youtu.be/x")
    assert opts["cookiesfrombrowser"] == ("chrome", "Profile 1", None, None)


def test_missing_cookie_file_reported(monkeypatch, tmp_path: Path):
    s = _settings(monkeypatch, YTDLP_COOKIES_FILE=str(tmp_path / "nope.txt"))
    assert s.cookies_mode == "missing_file"
    assert "cookiefile" not in build_ydl_opts(s, tmp_path, "mp4", 1080, None, _YtdlpLogger())


def test_node_path_env_is_ignored(monkeypatch):
    monkeypatch.setenv("NODE_PATH", "C:/some/modules/folder")
    monkeypatch.delenv("YTDLP_NODE_PATH", raising=False)
    s = load_settings()
    assert s.node_path is None or s.node_path.lower().endswith(("node", "node.exe"))


def test_rate_limit_detected_from_warnings():
    msg = friendly_ytdlp_error(
        Exception("ERROR: Sign in to confirm you’re not a bot."),
        warnings=["Unable to download webpage: HTTP Error 429: Too Many Requests"],
    )
    assert msg == RATE_LIMIT_MESSAGE


def test_bot_check_message_depends_on_cookies():
    exc = Exception("Sign in to confirm you’re not a bot")
    assert "Add YouTube cookies" in friendly_ytdlp_error(exc)
    assert "fresh cookies" in friendly_ytdlp_error(exc, cookies_configured=True)


# --- disk estimate --------------------------------------------------------------------------

def test_estimate_output_bytes_orders_of_magnitude():
    info = _info(duration=3600.0)
    copy_plan = build_plan(info, "mp4")
    assert estimate_output_bytes(copy_plan, info, 2_000_000_000) == pytest.approx(2.1e9, rel=0.01)
    prores = estimate_output_bytes(build_plan(info, "mov"), info, 0)
    assert 40e9 < prores < 100e9  # ProRes 422 1080p25: ~60 GB/hour


# --- end-to-end with real ffmpeg -----------------------------------------------------------

def _e2e(src: Path, fmt: str, quality: str, tmp_path: Path, ffmpeg_bin: str, ffprobe_bin: str):
    info = probe_file(src, ffprobe_path=ffprobe_bin)
    plan = build_plan(info, fmt, quality=quality)
    out = tmp_path / f"out{plan.output_ext}"
    convert_media(src, out, plan, info.duration, ffmpeg_path=ffmpeg_bin)
    expected = (plan.out_width, plan.out_height) if plan.out_width else None
    result = validate_output(out, info, fmt, ffprobe_path=ffprobe_bin, expected_size=expected)
    assert result.passed, [c for c in result.checks if not c.passed]
    return plan, result


def test_e2e_1080_source_downscaled_to_720(test_clips, tmp_path, ffmpeg_bin, ffprobe_bin):
    plan, result = _e2e(test_clips["ready.mp4"], "mp4", "720", tmp_path, ffmpeg_bin, ffprobe_bin)
    assert plan.video_action == "encode"
    assert (result.output_info.width, result.output_info.height) == (1280, 720)


def test_e2e_44k_audio_fast_path(tmp_path, ffmpeg_bin, ffprobe_bin):
    src = _run_ffmpeg(ffmpeg_bin, [
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=3",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "44100",
    ], tmp_path / "yt_like.mkv")
    plan, result = _e2e(src, "mp4", "1080", tmp_path, ffmpeg_bin, ffprobe_bin)
    assert plan.video_action == "copy" and plan.audio_action == "encode"
    assert result.output_info.sample_rate == 48000


def test_e2e_hdr_hlg_tonemapped(tmp_path, ffmpeg_bin, ffprobe_bin):
    src = _run_ffmpeg(ffmpeg_bin, [
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
        "-vf", "setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc,"
               "format=yuv420p10le",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
    ], tmp_path / "hlg.mp4")
    plan, result = _e2e(src, "mp4", "1080", tmp_path, ffmpeg_bin, ffprobe_bin)
    assert "tonemap" in _vf(plan)
    assert result.output_info.pix_fmt == "yuv420p"
    assert result.output_info.color_transfer == "bt709"


def test_e2e_cancel_kills_ffmpeg(tmp_path, ffmpeg_bin, ffprobe_bin):
    src = _run_ffmpeg(ffmpeg_bin, [
        "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=60",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv444p",
    ], tmp_path / "long.mkv")
    info = probe_file(src, ffprobe_path=ffprobe_bin)
    plan = build_plan(info, "mov")  # ProRes of 60 s 1080p: takes several seconds
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    out = tmp_path / "out.mov"
    t0 = time.monotonic()
    with pytest.raises(ConvertCancelled):
        convert_media(src, out, plan, info.duration, ffmpeg_path=ffmpeg_bin, cancel_event=cancel)
    assert time.monotonic() - t0 < 5
    assert not out.exists()


# --- API ---------------------------------------------------------------------------------

def test_api_quality_validation_cancel_and_health(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    with TestClient(create_app()) as client:
        bad = client.post("/api/jobs", data={"format": "mp4", "quality": "999",
                                              "url": "https://example.com/v"})
        assert bad.status_code == 400
        assert client.post("/api/jobs/does-not-exist/cancel").status_code == 404
        health = client.get("/api/health").json()
        assert health["encoder"]
        assert health["youtube_cookies"] in {"file", "browser", "none", "missing_file"}


def test_api_upload_with_quality_reports_timings(monkeypatch, tmp_path: Path, test_clips):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("VIDEO_ENCODER", "libx264")
    with TestClient(create_app()) as client:
        with test_clips["ready.mp4"].open("rb") as f:
            resp = client.post("/api/jobs", data={"format": "mp4", "quality": "720"},
                               files={"file": ("clip.mp4", f, "video/mp4")})
        job_id = resp.json()["id"]
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            state = client.get(f"/api/jobs/{job_id}").json()
            if state["status"] in {"done", "error"}:
                break
            time.sleep(0.1)
        assert state["status"] == "done", state
        report = state["report"]
        assert (report["width"], report["height"]) == (1280, 720)
        assert report["video_action"] == "encode"
        assert report["encoder"] == "CPU (x264)"
        assert "convert" in report["timings"]


def test_cookies_only_sent_to_youtube(monkeypatch, tmp_path: Path):
    cookie = tmp_path / "c.txt"
    cookie.write_text("# Netscape HTTP Cookie File\n")
    s = _settings(monkeypatch, YTDLP_COOKIES_FILE=str(cookie))
    for bad in ["https://evil.example.com/v", "https://youtube.com.evil.net/v",
                "https://notyoutube.com/watch?v=1"]:
        assert not cookies_allowed_for(bad)
        assert "cookiefile" not in build_ydl_opts(s, tmp_path, "mp4", 1080, None, _YtdlpLogger(), url=bad)
    for good in ["https://www.youtube.com/watch?v=1", "https://youtu.be/1", "https://m.youtube.com/x",
                 "https://music.youtube.com/watch?v=1"]:
        assert cookies_allowed_for(good)
