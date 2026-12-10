"""H.264 encoder selection: GPU (NVENC / Quick Sync / AMF) when it works, libx264 otherwise.

Listing an encoder in `ffmpeg -encoders` does not mean it works: the GPU driver may be too
old or the hardware missing. So each candidate is tested with a tiny real encode, once, and
the result is cached for the process lifetime.
"""

from __future__ import annotations

import logging
from app import proc as child_process
import subprocess
import sys
import threading
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VideoEncoder:
    name: str             # ffmpeg encoder name
    label: str            # human label for the UI/report
    base_args: tuple[str, ...]
    max_dimension: int    # largest width/height the encoder accepts
    is_gpu: bool = False

    def args(self) -> list[str]:
        return ["-c:v", self.name, *self.base_args]


LIBX264 = VideoEncoder(
    name="libx264",
    label="CPU (x264)",
    # "faster" is ~1.5x quicker than "medium" with a negligible quality difference at CRF 18.
    base_args=("-preset", "faster", "-crf", "18", "-profile:v", "high"),
    max_dimension=16384,
)

NVENC = VideoEncoder(
    name="h264_nvenc",
    label="NVIDIA GPU (NVENC)",
    base_args=(
        "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-cq", "19", "-b:v", "0",
        "-spatial-aq", "1", "-profile:v", "high",
    ),
    max_dimension=4096,
    is_gpu=True,
)

QSV = VideoEncoder(
    name="h264_qsv",
    label="Intel GPU (Quick Sync)",
    base_args=("-preset", "medium", "-global_quality", "20", "-profile:v", "high"),
    max_dimension=4096,
    is_gpu=True,
)

AMF = VideoEncoder(
    name="h264_amf",
    label="AMD GPU (AMF)",
    base_args=(
        "-quality", "quality", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20", "-qp_b", "22",
        "-profile:v", "high",
    ),
    max_dimension=4096,
    is_gpu=True,
)

VIDEOTOOLBOX = VideoEncoder(
    name="h264_videotoolbox",
    label="Apple GPU (VideoToolbox)",
    # -q:v = constant quality (Apple Silicon). allow_sw 0: fail the probe instead of
    # silently using Apple's slow software encoder.
    base_args=("-q:v", "65", "-allow_sw", "0", "-profile:v", "high"),
    max_dimension=4096,
    is_gpu=True,
)

GPU_CANDIDATES: tuple[VideoEncoder, ...] = (VIDEOTOOLBOX, NVENC, QSV, AMF)
BY_NAME = {e.name: e for e in (LIBX264, *GPU_CANDIDATES)}


def candidates_for(platform: str) -> tuple[VideoEncoder, ...]:
    """GPU encoders worth probing on this OS (each failed probe costs startup time)."""
    if platform == "darwin":
        return (VIDEOTOOLBOX,)
    return (NVENC, QSV, AMF)


@dataclass
class EncoderStatus:
    encoder: VideoEncoder
    hint: str | None = None          # advice shown in the UI, e.g. "update NVIDIA driver"
    tried: dict[str, str] = field(default_factory=dict)  # name -> "ok" | short failure reason


def _hint_from_failure(stderr: str) -> str | None:
    lower = stderr.lower()
    if "minimum required nvidia driver" in lower or "nvenc api version" in lower:
        return (
            "Your NVIDIA GPU can encode much faster, but its driver is too old for this FFmpeg. "
            "Update the NVIDIA driver (version 610 or newer) and restart the app."
        )
    return None


def _probe_encoder(ffmpeg: str, enc: VideoEncoder) -> tuple[bool, str]:
    cmd = [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=640x360:r=30",
        "-frames:v", "5",
        *enc.args(),
        "-pix_fmt", "yuv420p",
        "-f", "null", "-",
    ]
    try:
        proc = child_process.run(cmd, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    return proc.returncode == 0, (proc.stderr or "").strip()


def detect_encoder(ffmpeg: str | None, preference: str = "auto") -> EncoderStatus:
    """Return the best working H.264 encoder. `preference` is 'auto' or an ffmpeg encoder name."""
    if not ffmpeg:
        return EncoderStatus(encoder=LIBX264)

    pref = (preference or "auto").strip().lower()
    if pref != "auto":
        forced = BY_NAME.get(pref)
        if forced is None:
            logger.warning("Unknown VIDEO_ENCODER=%r, using auto-detection", preference)
        elif forced is LIBX264:
            return EncoderStatus(encoder=LIBX264, tried={"libx264": "forced"})
        else:
            ok, err = _probe_encoder(ffmpeg, forced)
            if ok:
                return EncoderStatus(encoder=forced, tried={forced.name: "ok"})
            logger.warning("Forced encoder %s failed, falling back to libx264: %s", forced.name, err)
            return EncoderStatus(encoder=LIBX264, hint=_hint_from_failure(err),
                                 tried={forced.name: err[:200]})

    status = EncoderStatus(encoder=LIBX264)
    for candidate in candidates_for(sys.platform):
        ok, err = _probe_encoder(ffmpeg, candidate)
        if ok:
            status.encoder = candidate
            status.tried[candidate.name] = "ok"
            status.hint = None
            break
        status.tried[candidate.name] = err.splitlines()[0][:200] if err else "failed"
        status.hint = status.hint or _hint_from_failure(err)
    logger.info("Video encoder selected: %s (tried: %s)", status.encoder.name, status.tried)
    return status


class EncoderCache:
    """Detect once, lazily, thread-safe."""

    def __init__(self, ffmpeg: str | None, preference: str = "auto") -> None:
        self._ffmpeg = ffmpeg
        self._preference = preference
        self._status: EncoderStatus | None = None
        self._lock = threading.Lock()

    def peek(self) -> EncoderStatus | None:
        """The detected encoder, or None while detection is still running (never blocks)."""
        return self._status

    def get(self) -> EncoderStatus:
        with self._lock:
            if self._status is None:
                self._status = detect_encoder(self._ffmpeg, self._preference)
            return self._status
