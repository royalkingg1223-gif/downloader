"""Install verified pure-Python downloader packages as an atomic, restart-only update."""
import hashlib
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from importlib.metadata import version
from pathlib import Path
from urllib.request import urlopen

from app.paths import DIRS

_LOCK = threading.Lock()
PACKAGES = {"yt-dlp": "yt_dlp", "yt-dlp-ejs": "yt_dlp_ejs"}


def activate():
    root = DIRS.user_data_path / "pylib"
    marker = root / "active"
    if marker.is_file():
        name = marker.read_text().strip()
        if Path(name).name == name and name.startswith("release-"):
            path = root / name
            if all((path / pkg).is_dir() for pkg in PACKAGES.values()):
                sys.path.insert(0, str(path))


def _get(url):
    with urlopen(url, timeout=15) as response:
        return response.read()


def check(force=False):
    with _LOCK:
        root = DIRS.user_data_path / "pylib"
        root.mkdir(parents=True, exist_ok=True)
        stamp = root / "checked"
        if not force and stamp.exists() and time.time() - stamp.stat().st_mtime < 86400:
            return "Checked today"
        stamp.touch()
        try:
            releases = {pkg: json.loads(_get(f"https://pypi.org/pypi/{pkg}/json")) for pkg in PACKAGES}
            if all(version(pkg) == data["info"]["version"] for pkg, data in releases.items()):
                return "Up to date"
            stage = Path(tempfile.mkdtemp(prefix="release-", dir=root))
            try:
                for pkg, data in releases.items():
                    wheel = next(w for w in data["urls"] if w["filename"].endswith("py3-none-any.whl"))
                    raw = _get(wheel["url"])
                    if hashlib.sha256(raw).hexdigest() != wheel["digests"]["sha256"]:
                        raise ValueError("Wheel checksum mismatch")
                    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                        archive.extractall(stage)
                    if not (stage / PACKAGES[pkg]).is_dir():
                        raise ValueError("Wheel package missing")
                pending = root / "active.tmp"
                pending.write_text(stage.name)
                pending.replace(root / "active")
            except Exception:
                shutil.rmtree(stage)
                raise
        except Exception as exc:
            return f"Update failed ({type(exc).__name__})"
        return "Update downloaded. Restart Media Converter to use it."
