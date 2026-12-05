"""FFmpeg subprocess runner: -progress parsing, speed reporting, cancellation, stderr capture."""

from __future__ import annotations

import logging
from app import proc as child_process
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


class ConvertCancelled(ConvertError):
    """Raised when the job was cancelled while FFmpeg was running."""


def _friendly_ffmpeg_error(stderr_tail: list[str]) -> str:
    """Distill a short user-friendly error message from the last lines of FFmpeg stderr."""
    for line in reversed(stderr_tail):
        clean = line.strip()
        if not clean:
            continue
        lower = clean.lower()
        if "no such file" in lower:
            return "Source file could not be read by FFmpeg."
        if "no space left" in lower:
            return "The disk is full. Free some space and try again."
        if "invalid data found" in lower:
            return "Input file appears corrupted or uses an unsupported container."
        if "could not find codec" in lower or "unknown encoder" in lower:
            return f"FFmpeg codec error: {clean[:140]}"
        if "conversion failed" in lower:
            continue
        return f"Conversion failed: {clean[:160]}"
    return "FFmpeg conversion failed."


def build_command(ffmpeg: str, src: Path, dst: Path, plan: Plan) -> list[str]:
    return [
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


def convert_media(
    input_path: str | Path,
    output_path: str | Path,
    plan: Plan,
    duration: float,
    on_progress: Callable[[float], None] | None = None,
    ffmpeg_path: str | None = None,
    on_speed: Callable[[float], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Run FFmpeg with the given Plan, streaming progress (0..100) and speed (x realtime)."""
    ffmpeg = ffmpeg_path or load_settings().ffmpeg_path
    if not ffmpeg:
        raise ConvertError("ffmpeg binary is not available")

    src = Path(input_path)
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_command(ffmpeg, src, dst, plan)
    logger.info("ffmpeg: %s", " ".join(cmd))

    proc = child_process.popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    stderr_tail: deque[str] = deque(maxlen=40)

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stderr_tail.append(line.rstrip("\r\n"))

    def _watch_cancel() -> None:
        assert cancel_event is not None
        while proc.poll() is None:
            if cancel_event.wait(0.25):
                proc.kill()
                return

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()
    if cancel_event is not None:
        threading.Thread(target=_watch_cancel, daemon=True).start()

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
        elif key == "speed" and on_speed is not None and val.endswith("x"):
            try:
                on_speed(float(val[:-1]))
            except ValueError:
                pass
        elif key == "progress" and val == "end":
            break

    proc.stdout.close()
    returncode = proc.wait()
    stderr_thread.join(timeout=5.0)

    if cancel_event is not None and cancel_event.is_set():
        dst.unlink(missing_ok=True)
        raise ConvertCancelled("Cancelled.")

    if returncode != 0:
        logger.error(
            "FFmpeg failed (exit %s) for %s -> %s:\n%s", returncode, src, dst, "\n".join(stderr_tail)
        )
        dst.unlink(missing_ok=True)
        raise ConvertError(_friendly_ffmpeg_error(list(stderr_tail)))

    if on_progress is not None:
        on_progress(100.0)

    return dst
