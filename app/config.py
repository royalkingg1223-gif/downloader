"""Environment-driven configuration and external tool resolution."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


def _resolve_binary(env_var: str, binary_name: str) -> str | None:
    """Resolve a binary path from an environment variable or system PATH."""
    configured = os.getenv(env_var, "").strip()
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return str(candidate)
        return shutil.which(configured)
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


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(value, minimum)


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    work_dir: Path
    max_upload_mb: int
    job_ttl_min: int
    max_workers: int
    ffmpeg_path: str | None
    ffprobe_path: str | None
    node_path: str | None
    deno_path: str | None

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def js_runtimes(self) -> dict[str, dict[str, str]]:
        """Return yt-dlp `js_runtimes` option enabling Deno/Node for EJS."""
        runtimes: dict[str, dict[str, str]] = {}
        if self.deno_path:
            runtimes["deno"] = {"path": self.deno_path}
        if self.node_path:
            runtimes["node"] = {"path": self.node_path}
        elif not runtimes:
            # Always declare node so yt-dlp allows Node EJS if available later on PATH.
            runtimes["node"] = {}
        return runtimes


def load_settings() -> Settings:
    """Load application settings from environment variables."""
    work_dir_raw = os.getenv("WORK_DIR", "").strip()
    work_dir = Path(work_dir_raw) if work_dir_raw else (BASE_DIR / "work")
    return Settings(
        host=os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_env_int("PORT", 8000, minimum=1),
        work_dir=work_dir,
        max_upload_mb=_env_int("MAX_UPLOAD_MB", 4096, minimum=1),
        job_ttl_min=_env_int("JOB_TTL_MIN", 60, minimum=1),
        max_workers=_env_int("MAX_WORKERS", 2, minimum=1),
        ffmpeg_path=_resolve_binary("FFMPEG_PATH", "ffmpeg"),
        ffprobe_path=_resolve_binary("FFPROBE_PATH", "ffprobe"),
        node_path=_resolve_binary("NODE_PATH", "node"),
        deno_path=_resolve_binary("DENO_PATH", "deno"),
    )
