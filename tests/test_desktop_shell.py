import hashlib
import io
import json
import sys
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import ytdlp_update
from app import jobs as job_module
from app.config import load_settings
from app.convert import ConvertCancelled
from desktop import bridge, main


@pytest.mark.parametrize("expected_status", ["done", "error", "cancelled"])
def test_native_file_is_opened_in_place(monkeypatch, tmp_path, test_clips, expected_status):
    work_dir = tmp_path / "work"
    monkeypatch.setenv("WORK_DIR", str(work_dir))
    monkeypatch.setenv("VIDEO_ENCODER", "libx264")
    monkeypatch.setattr(bridge, "DIRS", SimpleNamespace(user_data_path=tmp_path))
    original = tmp_path / "Camera footage.mp4"
    original_contents = (b"invalid media" if expected_status == "error"
                         else test_clips["ready.mp4"].read_bytes())
    original.write_bytes(original_contents)
    probed_paths = []
    probe_file = job_module.probe_file

    def record_probe(path, **kwargs):
        probed_paths.append(path)
        return probe_file(path, **kwargs)

    monkeypatch.setattr(job_module, "probe_file", record_probe)
    conversion_started = threading.Event()
    if expected_status == "cancelled":
        def wait_for_cancel(*, cancel_event, **kwargs):
            conversion_started.set()
            assert cancel_event.wait(10)
            raise ConvertCancelled("Cancelled.")

        monkeypatch.setattr(job_module, "convert_media", wait_for_cancel)

    jobs = job_module.JobManager(load_settings())
    api = bridge.Bridge(jobs, {})
    monkeypatch.setattr(api, "_dialog", lambda kind: original)
    try:
        assert api.pick_file() == {"native": True, "name": original.name, "size": len(original_contents)}
        job_id = api.submit_file("mp4", "source")
        if expected_status == "cancelled":
            assert conversion_started.wait(10)
            assert jobs.cancel(job_id)
    finally:
        jobs._executor.shutdown(wait=True)

    state = jobs.get_job_snapshot(job_id)
    assert state["status"] == expected_status, state
    assert state["quality"] == "source"
    assert probed_paths == [original]
    assert original.read_bytes() == original_contents
    job_dir = work_dir / job_id
    if expected_status == "done":
        assert state["report"]["checks_passed"] == state["report"]["checks_total"] == 8
        _, output, _ = jobs.get_download_target(job_id)
        assert output.parent == job_dir
        assert list(job_dir.iterdir()) == [output]
    elif expected_status == "cancelled":
        assert not job_dir.exists()
    else:
        assert not list(job_dir.iterdir())


def test_native_save_requires_validated_job_and_preserves_existing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(bridge, "DIRS", SimpleNamespace(user_data_path=tmp_path, user_log_path=tmp_path))
    source = tmp_path / "source"
    source.write_bytes(b"converted")
    jobs = SimpleNamespace(get_download_target=lambda jid: ("running", None, None))
    api = bridge.Bridge(jobs, {})
    with pytest.raises(ValueError):
        api.save_output("id")
    api._persist(ask=False, folder=str(tmp_path))
    jobs.get_download_target = lambda jid: ("done", source, "clip.mov")
    (tmp_path / "clip.mov").write_bytes(b"previous")
    assert Path(api.save_output("id")).read_bytes() == b"converted"
    assert (tmp_path / "clip.mov").read_bytes() == b"previous"


def test_instance_releases(tmp_path):
    with main.instance(tmp_path) as first:
        assert first
        with main.instance(tmp_path) as second:
            assert not second
    with main.instance(tmp_path) as again:
        assert again


@pytest.mark.parametrize("valid", [True, False])
def test_atomic_downloader_update(monkeypatch, tmp_path, valid):
    monkeypatch.setattr(ytdlp_update, "DIRS", SimpleNamespace(user_data_path=tmp_path))
    monkeypatch.setattr(ytdlp_update, "version", lambda name: "1")
    responses = {}
    for name, module in ytdlp_update.PACKAGES.items():
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as wheel:
            wheel.writestr(module + "/__init__.py", "")
        responses[name] = data.getvalue()
        sha = hashlib.sha256(responses[name]).hexdigest()
        responses[f"https://pypi.org/pypi/{name}/json"] = json.dumps({
            "info": {"version": "2"}, "urls": [{"filename": "dist-py3-none-any.whl",
            "url": name, "digests": {"sha256": sha if valid else "incorrect"}}]}).encode()
    monkeypatch.setattr(ytdlp_update, "_get", responses.__getitem__)
    result = ytdlp_update.check()
    marker = tmp_path / "pylib" / "active"
    assert marker.exists() == valid
    assert ytdlp_update.check() == "Checked today"
    if valid:
        monkeypatch.setattr(sys, "path", list(sys.path))
        ytdlp_update.activate()
        assert (Path(sys.path[0]) / "yt_dlp").is_dir()
    else:
        assert "failed" in result
