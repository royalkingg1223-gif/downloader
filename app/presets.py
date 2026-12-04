"""Pure preset decision functions mapping MediaInfo + output format to an FFmpeg Plan."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.probe import MediaInfo, parse_rate

SUPPORTED_FORMATS = ("mp4", "mov", "mp3", "wav")

_CODEC_LABELS: dict[str, str] = {
    "h264": "H.264",
    "hevc": "HEVC",
    "h265": "HEVC",
    "vp9": "VP9",
    "vp8": "VP8",
    "av1": "AV1",
    "prores": "ProRes",
    "mpeg4": "MPEG-4",
    "aac": "AAC",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "mp3": "MP3",
    "flac": "FLAC",
    "pcm_s16le": "PCM 16-bit",
    "pcm_s24le": "PCM 24-bit",
    "ac3": "AC-3",
    "eac3": "E-AC-3",
}

_FPS_LABELS: dict[str, str] = {
    "24000/1001": "23.976",
    "30000/1001": "29.97",
    "60000/1001": "59.94",
}


class PresetError(ValueError):
    """Raised when the source media lacks streams required by the chosen output format."""


@dataclass(frozen=True)
class Plan:
    mode: Literal["copy", "transcode"]
    output_format: str
    output_ext: str
    ffmpeg_args: list[str]
    fixes: list[str]


def _codec_label(codec: str | None) -> str:
    if not codec:
        return "Unknown"
    key = codec.lower()
    return _CODEC_LABELS.get(key, codec.upper())


def _sample_rate_label(sample_rate: int | None) -> str:
    if not sample_rate:
        return "unknown sample rate"
    if sample_rate == 44100:
        return "44.1 kHz"
    if sample_rate % 1000 == 0:
        return f"{sample_rate // 1000} kHz"
    return f"{sample_rate / 1000:.1f} kHz"


def _fps_label(target_fps: str) -> str:
    if target_fps in _FPS_LABELS:
        return _FPS_LABELS[target_fps]
    if target_fps.endswith("/1"):
        return target_fps[:-2]
    val = parse_rate(target_fps)
    return f"{val:.3f}".rstrip("0").rstrip(".") if val else target_fps


def _video_map(info: MediaInfo) -> str:
    if info.video_stream_index is not None:
        return f"0:{info.video_stream_index}"
    return "0:v:0"


def _audio_map(info: MediaInfo) -> str:
    if info.audio_stream_index is not None:
        return f"0:{info.audio_stream_index}"
    return "0:a:0?"


def _has_even_dimensions(info: MediaInfo) -> bool:
    return (
        info.width is not None
        and info.height is not None
        and info.width > 0
        and info.height > 0
        and info.width % 2 == 0
        and info.height % 2 == 0
    )


def _can_copy_mp4(info: MediaInfo) -> bool:
    if not info.has_video:
        return False
    video_ok = (
        info.video_codec == "h264"
        and info.pix_fmt == "yuv420p"
        and not info.is_vfr
        and _has_even_dimensions(info)
    )
    audio_ok = (not info.has_audio) or (
        info.audio_codec == "aac" and info.sample_rate == 48000
    )
    return video_ok and audio_ok


def build_plan(info: MediaInfo, output_format: str) -> Plan:
    """Compute the FFmpeg conversion Plan for the inspected MediaInfo and target format."""
    fmt = (output_format or "").strip().lower()
    if fmt not in SUPPORTED_FORMATS:
        raise PresetError(f"Unsupported format: {output_format}")

    if fmt in {"mp4", "mov"}:
        if not info.has_video:
            raise PresetError("This file has no video. Choose MP3 or WAV.")
        v_map = _video_map(info)
        a_map = _audio_map(info)
        target_fps = info.target_fps or "30/1"
        fps_text = _fps_label(target_fps)

        if fmt == "mp4":
            if _can_copy_mp4(info):
                args = ["-map", v_map]
                fixes = ["No re-encode needed"]
                if info.has_audio:
                    args += ["-map", a_map]
                else:
                    args += ["-an"]
                    fixes.append("Source has no audio")
                args += ["-c", "copy", "-movflags", "+faststart"]
                return Plan(
                    mode="copy",
                    output_format="mp4",
                    output_ext=".mp4",
                    ffmpeg_args=args,
                    fixes=fixes,
                )

            fixes: list[str] = []
            if info.is_vfr:
                fixes.append(f"Variable frame rate → constant {fps_text} fps")
            if info.video_codec != "h264":
                fixes.append(f"{_codec_label(info.video_codec)} → H.264")
            if info.pix_fmt != "yuv420p":
                fixes.append(f"Pixel format {info.pix_fmt or 'unknown'} → yuv420p")
            if info.width and info.height and not _has_even_dimensions(info):
                even_w = info.width - (info.width % 2)
                even_h = info.height - (info.height % 2)
                fixes.append(f"Odd size {info.width}×{info.height} → {even_w}×{even_h}")

            args = [
                "-map", v_map,
                *(["-map", a_map] if info.has_audio else ["-an"]),
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "18",
                "-profile:v", "high",
                "-pix_fmt", "yuv420p",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                "-fps_mode", "cfr",
                "-r", target_fps,
            ]
            if info.has_audio:
                if info.audio_codec != "aac":
                    fixes.append(f"{_codec_label(info.audio_codec)} → AAC 48 kHz")
                elif info.sample_rate != 48000:
                    fixes.append(f"{_sample_rate_label(info.sample_rate)} → 48 kHz")
                args += [
                    "-c:a", "aac",
                    "-b:a", "320k",
                    "-ar", "48000",
                    "-ac", "2",
                    "-af", "aresample=async=1:first_pts=0",
                ]
            else:
                fixes.append("Source has no audio")

            args += ["-movflags", "+faststart"]
            return Plan(
                mode="transcode",
                output_format="mp4",
                output_ext=".mp4",
                ffmpeg_args=args,
                fixes=fixes,
            )

        # fmt == "mov" (ProRes 422 for editing — always transcode)
        fixes = [f"{_codec_label(info.video_codec)} → ProRes 422 ({fps_text} fps CFR)"]
        if info.is_vfr:
            fixes.append(f"Variable frame rate → constant {fps_text} fps")

        args = [
            "-map", v_map,
            *(["-map", a_map] if info.has_audio else ["-an"]),
            "-c:v", "prores_ks",
            "-profile:v", "2",
            "-vendor", "apl0",
            "-pix_fmt", "yuv422p10le",
        ]
        if not _has_even_dimensions(info):
            if info.width and info.height:
                even_w = info.width - (info.width % 2)
                even_h = info.height - (info.height % 2)
                fixes.append(f"Odd size {info.width}×{info.height} → {even_w}×{even_h}")
            args += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]

        args += ["-fps_mode", "cfr", "-r", target_fps]

        if info.has_audio:
            if info.audio_codec != "pcm_s24le":
                fixes.append(f"{_codec_label(info.audio_codec)} → PCM 24-bit 48 kHz")
            elif info.sample_rate != 48000:
                fixes.append(f"{_sample_rate_label(info.sample_rate)} → 48 kHz")
            args += [
                "-c:a", "pcm_s24le",
                "-ar", "48000",
                "-af", "aresample=async=1:first_pts=0",
            ]
        else:
            fixes.append("Source has no audio")

        return Plan(
            mode="transcode",
            output_format="mov",
            output_ext=".mov",
            ffmpeg_args=args,
            fixes=fixes,
        )

    # Audio-only formats: mp3 / wav
    if not info.has_audio:
        raise PresetError("This file has no audio")

    a_map = _audio_map(info)
    if fmt == "mp3":
        fixes = [f"{_codec_label(info.audio_codec)} → MP3 320 kbps 48 kHz"]
        if info.sample_rate and info.sample_rate != 48000:
            fixes.append(f"{_sample_rate_label(info.sample_rate)} → 48 kHz")
        return Plan(
            mode="transcode",
            output_format="mp3",
            output_ext=".mp3",
            ffmpeg_args=["-map", a_map, "-vn", "-c:a", "libmp3lame", "-b:a", "320k", "-ar", "48000"],
            fixes=fixes,
        )

    # fmt == "wav"
    fixes = [f"{_codec_label(info.audio_codec)} → WAV PCM 24-bit 48 kHz"]
    if info.sample_rate and info.sample_rate != 48000:
        fixes.append(f"{_sample_rate_label(info.sample_rate)} → 48 kHz")
    return Plan(
        mode="transcode",
        output_format="wav",
        output_ext=".wav",
        ffmpeg_args=["-map", a_map, "-vn", "-c:a", "pcm_s24le", "-ar", "48000"],
        fixes=fixes,
    )
