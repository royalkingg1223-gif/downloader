"""FFmpeg subprocess runner with -progress pipe:1 parsing and stderr tail capture."""

from __future__ import annotations

import logging
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Callable

from app.config import load_settings
from app.presets import Plan

logger = logging.getLogger(__name__)


class ConvertError(Exception):
    """Raised when FFmpeg fails to convert the input file."""


def _friendly_ffmpeg_error(stderr_tail: list[str]) -> str:
    """Distill a short user-friendly error message from the last lines of FFmpeg stderr."""
    for line in reversed(stderr_tail):
        clean = line.strip()
        if not clean:
            continue
        lower = clean.lower()
        if "no such file" in lower:
            return "Source file could not be read by FFmpeg."
        if "invalid data found" in lower:
            return "Input file appears corrupted or uses an unsupported container."
        if "could not find codec" in lower or "unknown encoder" in lower:
            return f"FFmpeg codec error: {clean[:140]}"
        if "conversion failed" in lower:
            continue
        return f"Conversion failed: {clean[:160]}"
    return "FFmpeg conversion failed."


def convert_media(
    input_path: str | Path,
    output_path: str | Path,
    plan: Plan,
    duration: float,
    on_progress: Callable[[float], None] | None = None,
    ffmpeg_path: str | None = None,
) -> Path:
    """Run FFmpeg with the given Plan and stream progress updates (0..100)."""
    ffmpeg = ffmpeg_path or load_settings().ffmpeg_path
    if not ffmpeg:
        raise ConvertError("ffmpeg binary is not available")

    src = Path(input_path)
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-i", str(src),
        "-progress", "pipe:1",
        "-nostats",
        *plan.ffmpeg_args,
        str(dst),
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    stderr_tail: deque[str] = deque(maxlen=40)
    full_stderr: list[str] = []

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stripped = line.rstrip("\r\n")
            stderr_tail.append(stripped)
            full_stderr.append(stripped)

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    last_pct = -1.0
    if on_progress is not None:
        on_progress(0.0)
        last_pct = 0.0

    assert proc.stdout is not None
    duration_us = duration * 1_000_000.0 if duration and duration > 0 else 0.0

    for raw_line in proc.stdout:
        line = raw_line.strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        if key in {"out_time_us", "out_time_ms"} and val not in {"", "N/A"} and duration_us > 0:
            try:
                out_us = float(val)
            except ValueError:
                continue
            pct = max(0.0, min(99.0, (out_us / duration_us) * 100.0))
            if on_progress is not None and pct - last_pct >= 0.5:
                on_progress(round(pct, 1))
                last_pct = pct
        elif key == "progress" and val == "end":
            break

    proc.stdout.close()
    returncode = proc.wait()
    stderr_thread.join(timeout=5.0)

    if returncode != 0:
        logger.error(
            "FFmpeg failed (exit %s) for %s -> %s:\n%s",
            returncode,
            src,
            dst,
            "\n".join(full_stderr),
        )
        raise ConvertError(_friendly_ffmpeg_error(list(stderr_tail)))

    if on_progress is not None:
        on_progress(100.0)

    return dst
