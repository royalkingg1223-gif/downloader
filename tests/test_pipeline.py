"""End-to-end tests for convert + validate across all synthetic test clips and formats."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.acquire import friendly_ytdlp_error, sanitize_title, validate_url
from app.convert import convert_media
from app.main import create_app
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
    assert len(validation.checks) == 8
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


def test_sanitize_title_and_url_validation():
    assert validate_url("  https://youtube.com/watch?v=123  ") == "https://youtube.com/watch?v=123"
    assert validate_url("http://example.com/v.mp4") == "http://example.com/v.mp4"
    for bad in ["ftp://example.com/a.mp4", "file:///c:/windows/win.ini", "javascript:alert(1)", "not a url", ""]:
        with pytest.raises(ValueError):
            validate_url(bad)

    clean = sanitize_title("My Awesome Video (1080p) — café! " + "x" * 100)
    assert len(clean) <= 80
    assert clean.isascii()
    assert sanitize_title("!!!") == "media"


def test_friendly_ytdlp_error_mapping():
    assert "private" in friendly_ytdlp_error(Exception("ERROR: Private video. Sign in if you've been granted access")).lower()
    assert "unavailable" in friendly_ytdlp_error(Exception("ERROR: Video unavailable")).lower()
    assert "not a bot" in friendly_ytdlp_error(Exception("Sign in to confirm you’re not a bot")).lower()
    assert "unsupported" in friendly_ytdlp_error(Exception("ERROR: Unsupported URL: https://example.com")).lower()
    assert "403" in friendly_ytdlp_error(Exception("ERROR: Unable to download webpage: HTTP Error 403: Forbidden")).lower()
    assert "network" in friendly_ytdlp_error(Exception("ERROR: Unable to download webpage: Connection timed out")).lower()


def _wait_job(client: TestClient, job_id: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in {"done", "error"}:
            return data
        time.sleep(0.1)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


def test_api_health_and_missing_tool(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["ffmpeg"]
        assert body["ffprobe"]
        assert body["ytdlp"]

    monkeypatch.setenv("FFMPEG_PATH", str(tmp_path / "nonexistent_ffmpeg"))
    app_missing = create_app()
    with TestClient(app_missing) as client_missing:
        resp_missing = client_missing.get("/api/health")
        assert resp_missing.status_code == 503


def test_api_bad_url_scheme_and_invalid_requests(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    with TestClient(create_app()) as client:
        for bad_url in ["ftp://example.com/a.mp4", "file:///etc/passwd", "javascript:alert(1)", "example.com"]:
            resp = client.post("/api/jobs", data={"format": "mp4", "url": bad_url})
            assert resp.status_code == 400

        resp_no_input = client.post("/api/jobs", data={"format": "mp4"})
        assert resp_no_input.status_code == 400

        resp_bad_fmt = client.post("/api/jobs", data={"format": "avi", "url": "https://example.com/v"})
        assert resp_bad_fmt.status_code == 400


def test_api_upload_size_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    with TestClient(create_app()) as client:
        oversized = b"x" * (1024 * 1024 + 128)
        resp = client.post(
            "/api/jobs",
            data={"format": "mp4"},
            files={"file": ("too_big.mp4", oversized, "video/mp4")},
        )
        assert resp.status_code == 413


def test_api_serves_index_and_ttl_cleanup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import os
    work_dir = tmp_path / "work"
    stale = work_dir / "old-job-folder"
    stale.mkdir(parents=True)
    (stale / "temp.mp4").write_bytes(b"123")
    old_ts = time.time() - (120 * 60)
    os.utime(stale, (old_ts, old_ts))

    fresh = work_dir / "fresh-job-folder"
    fresh.mkdir(parents=True)
    (fresh / "temp.mp4").write_bytes(b"123")

    monkeypatch.setenv("WORK_DIR", str(work_dir))
    monkeypatch.setenv("JOB_TTL_MIN", "60")
    with TestClient(create_app()) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "Media Converter" in resp.text

    assert not stale.exists()
    assert fresh.exists()


def test_api_upload_pipeline_and_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    test_clips: dict[str, Path],
    ffprobe_bin: str,
):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    with TestClient(create_app()) as client:
        with test_clips["vfr.mp4"].open("rb") as f:
            resp = client.post(
                "/api/jobs",
                data={"format": "mp4"},
                files={"file": ("My Phone Clip (VFR).mp4", f, "video/mp4")},
            )
        assert resp.status_code == 200
        job_id = resp.json()["id"]

        state = _wait_job(client, job_id)
        assert state["status"] == "done", state
        assert state["stage"] == "done"
        assert state["report"]["checks_passed"] == 8
        assert state["report"]["checks_total"] == 8

        dl = client.get(f"/api/jobs/{job_id}/download")
        assert dl.status_code == 200
        assert "attachment" in dl.headers.get("content-disposition", "").lower()
        dl_path = tmp_path / "downloaded.mp4"
        dl_path.write_bytes(dl.content)
        probed = probe_file(dl_path, ffprobe_path=ffprobe_bin)
        assert probed.is_vfr is False
        assert probed.sample_rate == 48000

        # Audio-only file requested as MP4 -> friendly error
        with test_clips["audio.m4a"].open("rb") as f:
            resp_err = client.post(
                "/api/jobs",
                data={"format": "mp4"},
                files={"file": ("voice.m4a", f, "audio/mp4")},
            )
        assert resp_err.status_code == 200
        err_state = _wait_job(client, resp_err.json()["id"])
        assert err_state["status"] == "error"
        assert "This file has no video. Choose MP3 or WAV." in (err_state["error"] or "")

