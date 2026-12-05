"""FFprobe wrapper, MediaInfo inspection, VFR detection, and FPS snapping."""

from __future__ import annotations

import json
from app import proc as child_process
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.config import load_settings

STANDARD_FPS: tuple[tuple[str, float], ...] = (
    ("24000/1001", 24000 / 1001),
    ("24/1", 24.0),
    ("25/1", 25.0),
    ("30000/1001", 30000 / 1001),
    ("30/1", 30.0),
    ("50/1", 50.0),
    ("60000/1001", 60000 / 1001),
    ("60/1", 60.0),
)


class ProbeError(Exception):
    """Raised when ffprobe fails or the input cannot be inspected."""


@dataclass(frozen=True)
class MediaInfo:
    path: str
    container: str
    duration: float
    has_video: bool
    has_audio: bool
    video_codec: str | None = None
    video_profile: str | None = None
    pix_fmt: str | None = None
    width: int | None = None
    height: int | None = None
    r_frame_rate: str | None = None
    avg_frame_rate: str | None = None
    color_transfer: str | None = None
    rotation: int | None = None
    video_start_time: float | None = None
    video_stream_index: int | None = None
    audio_codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None
    audio_start_time: float | None = None
    audio_stream_index: int | None = None
    is_vfr: bool = False
    target_fps: str | None = None


def parse_rate(rate_str: str | None) -> float | None:
    """Parse an ffprobe rational frame rate string (e.g. '30000/1001') into a positive float."""
    if not rate_str:
        return None
    raw = str(rate_str).strip()
    if not raw or raw == "0/0":
        return None
    try:
        if "/" in raw:
            num_s, den_s = raw.split("/", 1)
            num = float(num_s)
            den = float(den_s)
            if den <= 0 or num <= 0:
                return None
            return num / den
        val = float(raw)
        return val if val > 0 else None
    except ValueError:
        return None


def detect_vfr(r_frame_rate: str | None, avg_frame_rate: str | None) -> bool:
    """Return True if r_frame_rate and avg_frame_rate differ by > 0.5% or either is 0/0."""
    r_fps = parse_rate(r_frame_rate)
    avg_fps = parse_rate(avg_frame_rate)
    if r_fps is None or avg_fps is None:
        return True
    diff = abs(r_fps - avg_fps) / max(r_fps, avg_fps)
    return diff > 0.005


def snap_fps(avg_frame_rate: str | None, r_frame_rate: str | None = None) -> str:
    """Snap avg_frame_rate to nearest standard broadcast FPS if within 2%, else nearest integer 1-120."""
    fps = parse_rate(avg_frame_rate)
    if fps is None:
        fps = parse_rate(r_frame_rate)
    if fps is None:
        return "30/1"

    best_rational, best_val = min(STANDARD_FPS, key=lambda item: abs(fps - item[1]))
    if abs(fps - best_val) / best_val <= 0.02:
        return best_rational

    rounded = int(round(fps))
    clamped = max(1, min(120, rounded))
    return f"{clamped}/1"


def _parse_float(value: object) -> float | None:
    if value is None or value == "N/A":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _parse_int(value: object) -> int | None:
    if value is None or value == "N/A":
        return None
    try:
        return int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _extract_rotation(stream: dict) -> int | None:
    for side in stream.get("side_data_list") or []:
        if isinstance(side, dict) and "rotation" in side:
            rot = _parse_int(side.get("rotation"))
            if rot is not None:
                return rot
    tags = stream.get("tags") or {}
    if isinstance(tags, dict) and "rotate" in tags:
        return _parse_int(tags.get("rotate"))
    return None


def run_ffprobe_json(file_path: str | Path, ffprobe_path: str | None = None) -> dict:
    """Execute ffprobe with JSON output and return the parsed dictionary."""
    target = Path(file_path)
    if not target.is_file():
        raise ProbeError(f"File not found: {target}")

    ffprobe = ffprobe_path or load_settings().ffprobe_path
    if not ffprobe:
        raise ProbeError("ffprobe binary is not available")

    cmd = [
        ffprobe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(target),
    ]
    proc = child_process.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err = proc.stderr.strip() or f"ffprobe exited with status {proc.returncode}"
        raise ProbeError(err)

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeError(f"Invalid ffprobe JSON output: {exc}") from exc

    if not isinstance(data, dict) or "streams" not in data:
        raise ProbeError("Unexpected ffprobe output structure")
    return data


def probe_file(file_path: str | Path, ffprobe_path: str | None = None) -> MediaInfo:
    """Inspect a media file using ffprobe and return structured MediaInfo."""
    data = run_ffprobe_json(file_path, ffprobe_path=ffprobe_path)
    fmt = data.get("format") or {}
    streams = data.get("streams") or []

    video_stream: dict | None = None
    audio_stream: dict | None = None

    for stream in streams:
        codec_type = stream.get("codec_type")
        if codec_type == "video":
            disposition = stream.get("disposition") or {}
            if disposition.get("attached_pic") == 1:
                continue
            if video_stream is None:
                video_stream = stream
        elif codec_type == "audio":
            if audio_stream is None:
                audio_stream = stream

    duration = _parse_float(fmt.get("duration"))
    if duration is None:
        stream_durations = [
            d for d in (_parse_float(s.get("duration")) for s in streams) if d is not None
        ]
        duration = max(stream_durations) if stream_durations else 0.0

    has_video = video_stream is not None
    has_audio = audio_stream is not None

    if has_video and video_stream is not None:
        r_rate = video_stream.get("r_frame_rate")
        avg_rate = video_stream.get("avg_frame_rate")
        is_vfr = detect_vfr(r_rate, avg_rate)
        target_fps = snap_fps(avg_rate, r_rate)
        v_codec = video_stream.get("codec_name")
        v_profile = video_stream.get("profile")
        pix_fmt = video_stream.get("pix_fmt")
        width = _parse_int(video_stream.get("width"))
        height = _parse_int(video_stream.get("height"))
        color_transfer = video_stream.get("color_transfer")
        rotation = _extract_rotation(video_stream)
        v_start = _parse_float(video_stream.get("start_time"))
        v_idx = _parse_int(video_stream.get("index"))
    else:
        r_rate = None
        avg_rate = None
        is_vfr = False
        target_fps = None
        v_codec = None
        v_profile = None
        pix_fmt = None
        width = None
        height = None
        color_transfer = None
        rotation = None
        v_start = None
        v_idx = None

    if has_audio and audio_stream is not None:
        a_codec = audio_stream.get("codec_name")
        sample_rate = _parse_int(audio_stream.get("sample_rate"))
        channels = _parse_int(audio_stream.get("channels"))
        a_start = _parse_float(audio_stream.get("start_time"))
        a_idx = _parse_int(audio_stream.get("index"))
    else:
        a_codec = None
        sample_rate = None
        channels = None
        a_start = None
        a_idx = None

    return MediaInfo(
        path=str(file_path),
        container=str(fmt.get("format_name") or ""),
        duration=duration,
        has_video=has_video,
        has_audio=has_audio,
        video_codec=v_codec,
        video_profile=v_profile,
        pix_fmt=pix_fmt,
        width=width,
        height=height,
        r_frame_rate=r_rate,
        avg_frame_rate=avg_rate,
        color_transfer=color_transfer,
        rotation=rotation,
        video_start_time=v_start,
        video_stream_index=v_idx,
        audio_codec=a_codec,
        sample_rate=sample_rate,
        channels=channels,
        audio_start_time=a_start,
        audio_stream_index=a_idx,
        is_vfr=is_vfr,
        target_fps=target_fps,
    )
