"""Pure preset decisions: (MediaInfo, format, quality, encoder) -> FFmpeg Plan.

Rule of thumb: never re-encode what is already editor-safe. Video and audio are decided
separately, so the common YouTube case (H.264 video + 44.1 kHz AAC) becomes
"copy video, re-encode audio only", which takes seconds instead of minutes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.encoders import LIBX264, VideoEncoder
from app.probe import MediaInfo, parse_rate

SUPPORTED_FORMATS = ("mp4", "mov", "mp3", "wav")

# Quality = max length of the SHORT side, so vertical videos are treated correctly.
QUALITY_LIMITS: dict[str, int | None] = {
    "720": 720,
    "1080": 1080,
    "1440": 1440,
    "2160": 2160,
    "source": None,
}
DEFAULT_QUALITY = "1080"

HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}

# HDR (PQ/HLG, e.g. iPhone footage) -> SDR BT.709. Without this, colours look washed out.
TONEMAP_FILTER = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
)

_CODEC_LABELS: dict[str, str] = {
    "h264": "H.264", "hevc": "HEVC", "h265": "HEVC", "vp9": "VP9", "vp8": "VP8",
    "av1": "AV1", "prores": "ProRes", "mpeg4": "MPEG-4", "aac": "AAC", "opus": "Opus",
    "vorbis": "Vorbis", "mp3": "MP3", "flac": "FLAC", "pcm_s16le": "PCM 16-bit",
    "pcm_s24le": "PCM 24-bit", "ac3": "AC-3", "eac3": "E-AC-3",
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
    mode: Literal["copy", "transcode"]      # "copy" = video stream copied untouched
    output_format: str
    output_ext: str
    ffmpeg_args: list[str]
    fixes: list[str]
    video_action: Literal["copy", "encode", "none"] = "none"
    audio_action: Literal["copy", "encode", "none"] = "none"
    encoder_label: str | None = None
    out_width: int | None = None
    out_height: int | None = None


def parse_quality(value: str | None) -> str:
    q = (value or DEFAULT_QUALITY).strip().lower().rstrip("p")
    if q in {"4k", "uhd"}:
        q = "2160"
    if q in {"original", "best", "max"}:
        q = "source"
    if q not in QUALITY_LIMITS:
        raise PresetError(f"Unsupported quality: {value}")
    return q


def _codec_label(codec: str | None) -> str:
    if not codec:
        return "Unknown"
    return _CODEC_LABELS.get(codec.lower(), codec.upper())


def _sample_rate_label(sample_rate: int | None) -> str:
    if not sample_rate:
        return "unknown sample rate"
    if sample_rate == 44100:
        return "44.1 kHz"
    if sample_rate % 1000 == 0:
        return f"{sample_rate // 1000} kHz"
    return f"{sample_rate / 1000:.1f} kHz"


def fps_label(target_fps: str) -> str:
    if target_fps in _FPS_LABELS:
        return _FPS_LABELS[target_fps]
    if target_fps.endswith("/1"):
        return target_fps[:-2]
    val = parse_rate(target_fps)
    return f"{val:.3f}".rstrip("0").rstrip(".") if val else target_fps


def _video_map(info: MediaInfo) -> str:
    return f"0:{info.video_stream_index}" if info.video_stream_index is not None else "0:v:0"


def _audio_map(info: MediaInfo) -> str:
    return f"0:{info.audio_stream_index}" if info.audio_stream_index is not None else "0:a:0?"


def _is_rotated(info: MediaInfo) -> bool:
    return bool(info.rotation) and (info.rotation % 360) != 0


def display_size(info: MediaInfo) -> tuple[int, int] | None:
    """Width/height as the viewer sees it (rotation applied)."""
    if not info.width or not info.height:
        return None
    w, h = info.width, info.height
    if _is_rotated(info) and abs(info.rotation or 0) % 180 == 90:
        w, h = h, w
    return w, h


def _even(n: float) -> int:
    return max(2, int(n) - (int(n) % 2))


def target_size(info: MediaInfo, max_short: int | None) -> tuple[int, int] | None:
    """Output size: short side capped at `max_short`, both sides even."""
    size = display_size(info)
    if size is None:
        return None
    w, h = size
    short = min(w, h)
    if max_short and short > max_short:
        scale = max_short / short
        w, h = w * scale, h * scale
        # round the long side to nearest even, keep the short side exact
        if w <= h:
            return _even(max_short), _even(round(h / 2) * 2)
        return _even(round(w / 2) * 2), _even(max_short)
    return _even(w), _even(h)


def is_hdr(info: MediaInfo) -> bool:
    return (info.color_transfer or "").lower() in HDR_TRANSFERS


def _video_copy_blockers(info: MediaInfo, max_short: int | None) -> list[str]:
    """Reasons the video stream can't be copied into an editor-safe MP4 (empty = copy it)."""
    reasons: list[str] = []
    fps_text = fps_label(info.target_fps or "30/1")
    if info.video_codec != "h264":
        reasons.append(f"{_codec_label(info.video_codec)} → H.264")
    if info.pix_fmt != "yuv420p":
        reasons.append(f"Pixel format {info.pix_fmt or 'unknown'} → yuv420p")
    if info.is_vfr:
        reasons.append(f"Variable frame rate → constant {fps_text} fps")
    if is_hdr(info):
        reasons.append("HDR → SDR (Rec.709)")
    if _is_rotated(info):
        reasons.append(f"Rotation {info.rotation}° applied")
    size = display_size(info)
    if size:
        w, h = size
        if max_short and min(w, h) > max_short:
            tw, th = target_size(info, max_short) or (w, h)
            reasons.append(f"Resized {w}×{h} → {tw}×{th}")
        elif w % 2 or h % 2:
            reasons.append(f"Odd size {w}×{h} → {_even(w)}×{_even(h)}")
    return reasons


def _video_filters(info: MediaInfo, max_short: int | None) -> list[str]:
    filters: list[str] = []
    if is_hdr(info):
        filters.append(TONEMAP_FILTER)
    size = display_size(info)
    tsize = target_size(info, max_short)
    if size and tsize and (size != tsize):
        filters.append(f"scale={tsize[0]}:{tsize[1]}:flags=lanczos")
    filters.append("format=yuv420p")
    return filters


def _color_tags(info: MediaInfo) -> list[str]:
    # Only after tone-mapping: the output really is Rec.709 then. Otherwise keep source tags.
    if is_hdr(info):
        return ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    return []


def _keyframe_interval(target_fps: str) -> str:
    # 1-second GOP: much smoother scrubbing in Premiere/Resolve than YouTube's long GOPs.
    fps = parse_rate(target_fps) or 30.0
    return str(max(1, round(fps)))


def _pick_encoder(encoder: VideoEncoder, info: MediaInfo, max_short: int | None) -> VideoEncoder:
    tsize = target_size(info, max_short)
    if tsize and max(tsize) > encoder.max_dimension:
        return LIBX264  # e.g. 8K: GPU H.264 encoders stop at 4096
    return encoder


def _audio_args_aac(info: MediaInfo, fixes: list[str]) -> list[str]:
    if info.audio_codec != "aac":
        fixes.append(f"{_codec_label(info.audio_codec)} → AAC 48 kHz")
    elif info.sample_rate != 48000:
        fixes.append(f"{_sample_rate_label(info.sample_rate)} → 48 kHz")
    elif (info.channels or 2) > 2:
        fixes.append(f"{info.channels}-channel → stereo")
    return [
        "-c:a", "aac", "-b:a", "320k", "-ar", "48000", "-ac", "2",
        "-af", "aresample=async=1:first_pts=0",
    ]


def _build_mp4(info: MediaInfo, max_short: int | None, encoder: VideoEncoder) -> Plan:
    v_map, a_map = _video_map(info), _audio_map(info)
    target_fps = info.target_fps or "30/1"
    blockers = _video_copy_blockers(info, max_short)
    fixes: list[str] = []
    args: list[str] = ["-map", v_map, *(["-map", a_map] if info.has_audio else [])]

    used_encoder: VideoEncoder | None = None
    tsize = target_size(info, max_short)
    if not blockers:
        video_action = "copy"
        args += ["-c:v", "copy"]
        fixes.append("Video copied without re-encoding (no quality loss)")
    else:
        video_action = "encode"
        used_encoder = _pick_encoder(encoder, info, max_short)
        fixes.extend(blockers)
        args += [
            *used_encoder.args(),
            "-pix_fmt", "yuv420p",
            "-vf", ",".join(_video_filters(info, max_short)),
            "-fps_mode", "cfr", "-r", target_fps,
            "-g", _keyframe_interval(target_fps),
            *_color_tags(info),
        ]

    if info.has_audio:
        audio_ok = (
            info.audio_codec == "aac" and info.sample_rate == 48000 and (info.channels or 2) <= 2
        )
        if audio_ok:
            audio_action = "copy"
            args += ["-c:a", "copy"]
        else:
            audio_action = "encode"
            args += _audio_args_aac(info, fixes)
    else:
        audio_action = "none"
        args += ["-an"]
        fixes.append("Source has no audio")

    if video_action == "copy" and audio_action != "encode":
        fixes.insert(0, "No re-encode needed")

    args += ["-sn", "-dn", "-map_metadata", "-1", "-movflags", "+faststart"]
    return Plan(
        mode="copy" if video_action == "copy" else "transcode",
        output_format="mp4",
        output_ext=".mp4",
        ffmpeg_args=args,
        fixes=fixes,
        video_action=video_action,
        audio_action=audio_action,
        encoder_label=used_encoder.label if used_encoder else None,
        out_width=tsize[0] if tsize else None,
        out_height=tsize[1] if tsize else None,
    )


def _build_mov(info: MediaInfo, max_short: int | None) -> Plan:
    v_map, a_map = _video_map(info), _audio_map(info)
    target_fps = info.target_fps or "30/1"
    fps_text = fps_label(target_fps)
    tsize = target_size(info, max_short)
    fixes = [f"{_codec_label(info.video_codec)} → ProRes 422 ({fps_text} fps CFR)"]
    fixes += [b for b in _video_copy_blockers(info, max_short)
              if not b.startswith(("Pixel format", f"{_codec_label(info.video_codec)} →"))]

    filters = [f for f in _video_filters(info, max_short) if f != "format=yuv420p"]
    filters.append("format=yuv422p10le")
    args = [
        "-map", v_map,
        *(["-map", a_map] if info.has_audio else ["-an"]),
        # prores_aw writes the same ProRes 422 (apcn) as prores_ks but ran 5.7x faster
        # at 1080p30 on the same machine (30 fps vs 5 fps). It is FFmpeg's default ProRes encoder.
        "-c:v", "prores_aw", "-profile:v", "2", "-vendor", "apl0",
        "-pix_fmt", "yuv422p10le",
        "-vf", ",".join(filters),
        "-fps_mode", "cfr", "-r", target_fps,
        *_color_tags(info),
    ]
    if info.has_audio:
        if info.audio_codec != "pcm_s24le":
            fixes.append(f"{_codec_label(info.audio_codec)} → PCM 24-bit 48 kHz")
        elif info.sample_rate != 48000:
            fixes.append(f"{_sample_rate_label(info.sample_rate)} → 48 kHz")
        args += ["-c:a", "pcm_s24le", "-ar", "48000", "-af", "aresample=async=1:first_pts=0"]
    else:
        fixes.append("Source has no audio")
    args += ["-sn", "-dn", "-map_metadata", "-1"]

    return Plan(
        mode="transcode",
        output_format="mov",
        output_ext=".mov",
        ffmpeg_args=args,
        fixes=fixes,
        video_action="encode",
        audio_action="encode" if info.has_audio else "none",
        encoder_label="ProRes (CPU)",
        out_width=tsize[0] if tsize else None,
        out_height=tsize[1] if tsize else None,
    )


def build_plan(
    info: MediaInfo,
    output_format: str,
    quality: str = "source",
    encoder: VideoEncoder = LIBX264,
) -> Plan:
    """Compute the FFmpeg Plan for the inspected file, output format and quality cap."""
    fmt = (output_format or "").strip().lower()
    if fmt not in SUPPORTED_FORMATS:
        raise PresetError(f"Unsupported format: {output_format}")
    max_short = QUALITY_LIMITS[parse_quality(quality)]

    if fmt in {"mp4", "mov"}:
        if not info.has_video:
            raise PresetError("This file has no video. Choose MP3 or WAV.")
        if fmt == "mp4":
            return _build_mp4(info, max_short, encoder)
        return _build_mov(info, max_short)

    if not info.has_audio:
        raise PresetError("This file has no audio")

    a_map = _audio_map(info)
    sr_fix = (
        [f"{_sample_rate_label(info.sample_rate)} → 48 kHz"]
        if info.sample_rate and info.sample_rate != 48000 else []
    )
    if fmt == "mp3":
        return Plan(
            mode="transcode", output_format="mp3", output_ext=".mp3",
            ffmpeg_args=["-map", a_map, "-vn", "-c:a", "libmp3lame", "-b:a", "320k",
                         "-ar", "48000", "-map_metadata", "-1"],
            fixes=[f"{_codec_label(info.audio_codec)} → MP3 320 kbps 48 kHz", *sr_fix],
            audio_action="encode",
        )
    return Plan(
        mode="transcode", output_format="wav", output_ext=".wav",
        ffmpeg_args=["-map", a_map, "-vn", "-c:a", "pcm_s24le", "-ar", "48000",
                     "-map_metadata", "-1"],
        fixes=[f"{_codec_label(info.audio_codec)} → WAV PCM 24-bit 48 kHz", *sr_fix],
        audio_action="encode",
    )
