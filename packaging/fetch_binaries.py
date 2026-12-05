"""Fetch and verify the pinned native tools for the build host."""
import hashlib
import json
import platform
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def fetch():
    os_name = {"win32": "win", "darwin": "mac"}[sys.platform]
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64"}[platform.machine().lower()]
    manifest = json.loads((ROOT / "packaging/binaries.json").read_text())
    dest = ROOT / "build/bin"
    dest.mkdir(parents=True, exist_ok=True)
    for asset in manifest[f"{os_name}-{arch}"]:
        archive = dest.parent / asset["url"].rsplit("/", 1)[1]
        if not archive.exists():
            with urlopen(asset["url"], timeout=60) as source, archive.open("wb") as out:
                shutil.copyfileobj(source, out)
        with archive.open("rb") as inp:
            digest = hashlib.file_digest(inp, "sha256").hexdigest()
        if digest != asset["sha256"]:
            archive.unlink()
            raise ValueError("Archive checksum mismatch")
        zipped = zipfile.is_zipfile(archive)
        with (zipfile.ZipFile(archive) if zipped else tarfile.open(archive)) as package:
            names = package.namelist() if zipped else package.getnames()
            for tool in asset["tools"]:
                filename = tool + (".exe" if os_name == "win" else "")
                member, = [n for n in names if Path(n).name == filename]
                with (package.open(member) if zipped else package.extractfile(member)) as src:
                    with (dest / filename).open("wb") as out:
                        shutil.copyfileobj(src, out)
                (dest / filename).chmod(0o755)


if __name__ == "__main__":
    fetch()
