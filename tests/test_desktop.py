import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app import paths, proc
from app.main import create_app


def test_bundle_tool(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    binary = tmp_path / "bin" / ("deno.exe" if sys.platform == "win32" else "deno")
    binary.parent.mkdir()
    binary.touch()
    assert Path(paths.resolve_binary("TEST_DENO", "deno")) == binary


def test_child_process():
    assert proc.run([sys.executable, "-c", "print(17)"], capture_output=True).stdout.strip() == b"17"


def test_desktop_access(monkeypatch, tmp_path):
    monkeypatch.setenv("WORK_DIR", str(tmp_path))
    monkeypatch.setenv("DESKTOP_MODE", "1")
    monkeypatch.setenv("DESKTOP_HOST", "127.0.0.1:1234")
    monkeypatch.setenv("DESKTOP_TOKEN", "example")
    client = TestClient(create_app(), base_url="http://127.0.0.1:1234")
    assert client.get("/api/health").status_code == 403
    assert client.get("/", headers={"host": "wrong"}).status_code == 403
    with client:
        assert client.get("/api/jobs/missing", headers={"X-Desktop-Token": "example"}).status_code == 404
