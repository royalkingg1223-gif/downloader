import os
import sys
import shutil
from pathlib import Path
from platformdirs import PlatformDirs

BASE_DIR = Path(__file__).resolve().parent.parent
DIRS = PlatformDirs("Media Converter", "Scale One Lab")


def resolve_binary(env_var: str, binary_name: str) -> str | None:
    """Resolve a binary path from an environment variable or system PATH."""
    configured = os.getenv(env_var, "").strip()
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return str(candidate)
        return shutil.which(configured)
    name = binary_name + (".exe" if os.name == "nt" else "")
    for root in (Path(getattr(sys, "_MEIPASS", BASE_DIR)), Path(sys.executable).parent):
        bundled = root / "bin" / name
        if bundled.is_file():
            return str(bundled)
    found = shutil.which(binary_name)
    if found:
        return found
    # Fallback on Windows when winget added FFmpeg to User PATH after this shell started.
    if os.name == "nt" and binary_name in {"ffmpeg", "ffprobe"}:
        local_app_data = os.getenv("LOCALAPPDATA", "")
        if local_app_data:
            winget_pkgs = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
            if winget_pkgs.is_dir():
                matches = sorted(winget_pkgs.glob(f"Gyan.FFmpeg*/**/bin/{binary_name}.exe"))
                if matches:
                    return str(matches[-1])
    return None


