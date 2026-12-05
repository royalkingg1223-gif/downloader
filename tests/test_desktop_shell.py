import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import ytdlp_update
from desktop import bridge, main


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
