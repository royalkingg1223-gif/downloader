"""Output media validation using ffprobe against editor-readiness checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.probe import MediaInfo, ProbeError, detect_vfr, probe_file


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    message: str


@dataclass(frozen=True)
class ValidationResult:
    passed: bool
    checks: list[CheckResult]
    output_info: MediaInfo | None
    error: str | None = None


def validate_output(
    output_path: str | Path,
    source_info: MediaInfo,
    output_format: str,
    ffprobe_path: str | None = None,
    expected_size: tuple[int, int] | None = None,
) -> ValidationResult:
    """Validate the converted file against all 8 editor-readiness checks."""
    fmt = (output_format or "").strip().lower()
    target = Path(output_path)
    checks: list[CheckResult] = []

    # 1. File exists and size > 0
    if not target.is_file():
        checks.append(CheckResult("File exists", False, "Output file does not exist"))
        return ValidationResult(False, checks, None, checks[0].message)

    size_bytes = target.stat().st_size
    if size_bytes <= 0:
        checks.append(CheckResult("File exists", False, "Output file is empty (0 bytes)"))
        return ValidationResult(False, checks, None, checks[0].message)
    checks.append(CheckResult("File exists", True, f"Output size {size_bytes:,} bytes"))

    try:
        out_info = probe_file(target, ffprobe_path=ffprobe_path)
    except ProbeError as exc:
        err = f"Failed to probe output: {exc}"
        checks.append(CheckResult("Streams", False, err))
        return ValidationResult(False, checks, None, err)

    is_video_fmt = fmt in {"mp4", "mov"}
    expect_audio = (fmt in {"mp3", "wav"}) or source_info.has_audio

    # 2. Expected streams present
    if is_video_fmt:
        if not out_info.has_video:
            checks.append(CheckResult("Streams", False, "Missing expected video stream"))
        elif expect_audio and not out_info.has_audio:
            checks.append(CheckResult("Streams", False, "Missing expected audio stream"))
        else:
            desc = "Video + audio present" if out_info.has_audio else "Video present (source has no audio)"
            checks.append(CheckResult("Streams", True, desc))
    else:
        if not out_info.has_audio:
            checks.append(CheckResult("Streams", False, "Missing expected audio stream"))
        else:
            checks.append(CheckResult("Streams", True, "Audio stream present"))

    # 3. Codecs as expected
    if fmt == "mp4":
        v_ok = out_info.video_codec == "h264"
        a_ok = (not expect_audio) or (out_info.audio_codec == "aac")
        if v_ok and a_ok:
            msg = "H.264 / AAC" if expect_audio else "H.264 (video only)"
            checks.append(CheckResult("Codecs", True, msg))
        else:
            checks.append(
                CheckResult(
                    "Codecs",
                    False,
                    f"Unexpected codecs: video={out_info.video_codec}, audio={out_info.audio_codec}",
                )
            )
    elif fmt == "mov":
        v_ok = out_info.video_codec == "prores"
        a_ok = (not expect_audio) or (out_info.audio_codec == "pcm_s24le")
        if v_ok and a_ok:
            msg = "ProRes 422 / PCM 24-bit" if expect_audio else "ProRes 422 (video only)"
            checks.append(CheckResult("Codecs", True, msg))
        else:
            checks.append(
                CheckResult(
                    "Codecs",
                    False,
                    f"Unexpected codecs: video={out_info.video_codec}, audio={out_info.audio_codec}",
                )
            )
    elif fmt == "mp3":
        if out_info.audio_codec == "mp3":
            checks.append(CheckResult("Codecs", True, "MP3"))
        else:
            checks.append(CheckResult("Codecs", False, f"Expected mp3 audio, got {out_info.audio_codec}"))
    elif fmt == "wav":
        if out_info.audio_codec == "pcm_s24le":
            checks.append(CheckResult("Codecs", True, "PCM 24-bit"))
        else:
            checks.append(CheckResult("Codecs", False, f"Expected pcm_s24le audio, got {out_info.audio_codec}"))
    else:
        checks.append(CheckResult("Codecs", False, f"Unsupported format: {fmt}"))

    # 4. Audio sample rate is 48000
    if expect_audio:
        if out_info.sample_rate == 48000:
            checks.append(CheckResult("Sample rate", True, "48000 Hz"))
        else:
            checks.append(
                CheckResult("Sample rate", False, f"Expected 48000 Hz audio, got {out_info.sample_rate} Hz")
            )
    else:
        checks.append(CheckResult("Sample rate", True, "N/A (source has no audio)"))

    # 5. Video is CFR (r_frame_rate == avg_frame_rate within 0.5%)
    if is_video_fmt:
        if out_info.has_video and not detect_vfr(out_info.r_frame_rate, out_info.avg_frame_rate):
            checks.append(CheckResult("Constant frame rate", True, f"CFR ({out_info.avg_frame_rate})"))
        else:
            checks.append(
                CheckResult(
                    "Constant frame rate",
                    False,
                    f"Video is not CFR (r={out_info.r_frame_rate}, avg={out_info.avg_frame_rate})",
                )
            )
    else:
        checks.append(CheckResult("Constant frame rate", True, "N/A (audio-only format)"))

    # 6. Duration within max(0.5 s, 1%) of the source duration
    if source_info.duration > 0:
        tolerance = max(0.5, 0.01 * source_info.duration)
        diff = abs(out_info.duration - source_info.duration)
        if diff <= tolerance:
            checks.append(
                CheckResult("Duration", True, f"{out_info.duration:.2f}s (diff {diff:.2f}s <= {tolerance:.2f}s)")
            )
        else:
            checks.append(
                CheckResult(
                    "Duration",
                    False,
                    f"Duration mismatch: output {out_info.duration:.2f}s vs source {source_info.duration:.2f}s",
                )
            )
    else:
        if out_info.duration > 0:
            checks.append(CheckResult("Duration", True, f"{out_info.duration:.2f}s"))
        else:
            checks.append(CheckResult("Duration", False, "Output duration is 0s"))

    # 7. A/V start offset: |video start_time - audio start_time| < 0.05 s
    if is_video_fmt and out_info.has_video and out_info.has_audio:
        v_start = out_info.video_start_time if out_info.video_start_time is not None else 0.0
        a_start = out_info.audio_start_time if out_info.audio_start_time is not None else 0.0
        offset = abs(v_start - a_start)
        if offset < 0.05:
            checks.append(CheckResult("A/V sync offset", True, f"Offset {offset:.4f}s (< 0.05s)"))
        else:
            checks.append(
                CheckResult("A/V sync offset", False, f"A/V start offset too large: {offset:.3f}s")
            )
    else:
        checks.append(CheckResult("A/V sync offset", True, "N/A (single-stream output)"))

    # 8. Resolution matches the plan (quality cap applied, even dimensions)
    if is_video_fmt and out_info.has_video:
        w, h = out_info.width or 0, out_info.height or 0
        if expected_size and (w, h) != tuple(expected_size):
            checks.append(
                CheckResult("Resolution", False, f"Expected {expected_size[0]}×{expected_size[1]}, got {w}×{h}")
            )
        elif w % 2 or h % 2:
            checks.append(CheckResult("Resolution", False, f"Odd dimensions {w}×{h}"))
        else:
            checks.append(CheckResult("Resolution", True, f"{w}×{h}"))
    else:
        checks.append(CheckResult("Resolution", True, "N/A (audio-only format)"))

    failed = [c for c in checks if not c.passed]
    return ValidationResult(
        passed=len(failed) == 0,
        checks=checks,
        output_info=out_info,
        error=failed[0].message if failed else None,
    )
