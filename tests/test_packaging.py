import hashlib
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest


def module(name):
    path = Path(__file__).resolve().parents[1] / "packaging" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_platform_icons(tmp_path):
    icons = module("icons")
    (tmp_path / "packaging").mkdir()
    svg = Path(icons.__file__).with_name("icon.svg")
    (tmp_path / "packaging/icon.svg").write_bytes(svg.read_bytes())
    icons.generate(tmp_path)
    assert (tmp_path / "build/app.ico").read_bytes()[:6] == bytes.fromhex("000001000600")
    assert (tmp_path / "build/app.icns").read_bytes().startswith(b"icns")


def test_tool_archive_checksum(monkeypatch, tmp_path):
    fetcher = module("fetch_binaries")
    monkeypatch.setattr(fetcher, "ROOT", tmp_path)
    monkeypatch.setattr(fetcher.sys, "platform", "win32")
    monkeypatch.setattr(fetcher.platform, "machine", lambda: "AMD64")
    (tmp_path / "build").mkdir()
    (tmp_path / "packaging").mkdir()
    archive = tmp_path / "build/media.zip"
    with zipfile.ZipFile(archive, "w") as f:
        f.writestr("tools/ffmpeg.exe", b"tool")
    spec = {"url": "https://example.invalid/media.zip", "tools": ["ffmpeg"],
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
    (tmp_path / "packaging/binaries.json").write_text(json.dumps({"win-x64": [spec]}))
    fetcher.fetch()
    assert (tmp_path / "build/bin/ffmpeg.exe").read_bytes() == b"tool"
    archive.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        fetcher.fetch()
