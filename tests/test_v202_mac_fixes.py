"""2.0.2: Mac save location is visible and automatic; slow downloads are diagnosable."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import encoders
from app.acquire import js_challenge_failed
from app.main import create_app, js_runtime_status
from desktop import bridge


# --- GPU detection: only probe encoders that can exist on this OS --------------------------

def test_mac_probes_only_videotoolbox():
    assert encoders.candidates_for("darwin") == (encoders.VIDEOTOOLBOX,)


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_pc_never_probes_videotoolbox(platform):
    found = encoders.candidates_for(platform)
    assert encoders.VIDEOTOOLBOX not in found
    assert encoders.NVENC in found


def test_peek_never_blocks_while_detection_runs(monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_detect(*_args, **_kwargs):
        started.set()
        release.wait(5)
        return encoders.EncoderStatus(encoder=encoders.LIBX264)

    monkeypatch.setattr(encoders, "detect_encoder", slow_detect)
    cache = encoders.EncoderCache("ffmpeg")
    worker = threading.Thread(target=cache.get)
    worker.start()
    assert started.wait(5)
    assert cache.peek() is None  # returns at once instead of waiting on the probe
    release.set()
    worker.join(5)
    assert cache.peek().encoder is encoders.LIBX264


# --- YouTube JavaScript challenge: the main cause of throttled downloads -------------------

@pytest.mark.parametrize("warning", [
    "[youtube] abc: No supported JavaScript runtime could be found.",
    "[youtube] abc: n challenge solving failed: Some formats may be missing.",
])
def test_challenge_failure_is_detected(warning):
    assert js_challenge_failed([warning])


def test_normal_warnings_are_not_challenge_failures():
    assert not js_challenge_failed(["[youtube] abc: Falling back to generic n function search"])
    assert not js_challenge_failed([])


def test_js_runtime_status_runs_the_binary():
    js_runtime_status.cache_clear()
    assert js_runtime_status(sys.executable, None)  # any binary that answers --version
    assert js_runtime_status(None, None) is None
    assert js_runtime_status(str(Path("definitely-missing-deno")), None) is None
    js_runtime_status.cache_clear()


def test_health_reports_js_runtime_and_never_waits_for_gpu(monkeypatch, tmp_path):
    monkeypatch.setenv("WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setattr(encoders.EncoderCache, "get", lambda self: threading.Event().wait(0))
    with TestClient(create_app()) as client:
        health = client.get("/api/health").json()
    assert "js_runtime" in health
    if health["ffmpeg"]:
        assert health["encoder"] == "Detecting…"


# --- Save location: visible, automatic, and a way out when the folder fails ----------------

def _bridge(monkeypatch, tmp_path, status="done"):
    monkeypatch.setattr(bridge, "DIRS", SimpleNamespace(user_data_path=tmp_path, user_log_path=tmp_path))
    source = tmp_path / "source.mp4"
    source.write_bytes(b"converted")
    jobs = SimpleNamespace(get_download_target=lambda jid: (status, source, "clip.mp4"))
    return bridge.Bridge(jobs, {})


def test_new_install_saves_without_asking(monkeypatch, tmp_path):
    api = _bridge(monkeypatch, tmp_path)
    info = api.app_info()
    assert info["ask"] is False
    assert info["folder"] == str(Path.home() / "Downloads")
    assert info["home"] == str(Path.home())
    assert info["file_manager"] in {"Finder", "File Explorer", "folder"}


def test_auto_save_lands_in_chosen_folder_with_unique_names(monkeypatch, tmp_path):
    api = _bridge(monkeypatch, tmp_path)
    folder = tmp_path / "Edits"
    api._persist(folder=str(folder))
    first, second = Path(api.save_output("id")), Path(api.save_output("id"))
    assert first == folder / "clip.mp4"
    assert second == folder / "clip (1).mp4"
    assert first.read_bytes() == second.read_bytes() == b"converted"


def test_choose_forces_save_dialog_even_when_auto_saving(monkeypatch, tmp_path):
    api = _bridge(monkeypatch, tmp_path)
    target = tmp_path / "picked" / "mine.mp4"
    target.parent.mkdir()
    calls = []

    def fake_dialog(kind, **options):
        calls.append(kind)
        return target

    api._dialog = fake_dialog
    assert api.save_output("id", True) == str(target)
    assert calls == ["SAVE"]
    assert target.read_bytes() == b"converted"


def test_cancelled_save_dialog_saves_nothing(monkeypatch, tmp_path):
    api = _bridge(monkeypatch, tmp_path)
    api._dialog = lambda kind, **options: None
    assert api.save_output("id", True) is None


def test_save_refuses_unvalidated_output(monkeypatch, tmp_path):
    api = _bridge(monkeypatch, tmp_path, status="running")
    with pytest.raises(ValueError):
        api.save_output("id")


def test_ui_shows_save_folder_and_saved_path():
    static = Path(__file__).resolve().parent.parent / "static"
    html = (static / "index.html").read_text("utf8")
    js = (static / "app.js").read_text("utf8")
    for element in ('id="save-row"', 'id="save-folder"', 'id="save-change"', 'id="saved-to"'):
        assert element in html
    assert "defaults.ask ?? false" in js
    assert "js_challenge_failed" in js


# --- Release workflow: Windows and Intel ship without waiting for Apple Silicon -------------

def test_release_does_not_wait_for_apple_silicon_runner():
    workflows = Path(__file__).resolve().parent.parent / ".github" / "workflows"
    build = (workflows / "build.yml").read_text("utf8")
    one = (workflows / "build-one.yml").read_text("utf8")
    release = build.split("\n  release:\n", 1)[1].split("\n  attach-arm64:\n", 1)[0]
    assert "needs: build\n" in release  # only the Windows + Intel matrix
    assert "mac-arm64" not in build.split("\n  build-arm64:\n", 1)[0]
    assert "needs: [release, build-arm64]" in build
    assert "workflow_call:" in one and "--self-test" in one
    assert "\t" not in build + one  # YAML forbids tabs
