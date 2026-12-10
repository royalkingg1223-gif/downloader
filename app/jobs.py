"""In-memory job store, ThreadPoolExecutor worker orchestration, cancellation, and TTL cleanup."""

from __future__ import annotations

import os
import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.acquire import AcquireCancelled, AcquireError, download_url, sanitize_title
from app.config import Settings
from app.convert import ConvertCancelled, ConvertError, convert_media
from app.encoders import LIBX264, EncoderCache
from app.presets import QUALITY_LIMITS, Plan, PresetError, build_plan, parse_quality
from app.probe import MediaInfo, ProbeError, parse_rate, probe_file
from app.validate import ValidationResult, validate_output

logger = logging.getLogger(__name__)

JobStatus = Literal["queued", "running", "done", "error", "cancelled"]
JobStage = Literal["downloading", "inspecting", "converting", "validating", "done"]

_CLEANUP_INTERVAL_SECONDS = 300.0
_DISK_HEADROOM_BYTES = 300 * 1024 * 1024


class JobCancelled(Exception):
    pass


class DiskSpaceError(Exception):
    pass


@dataclass
class Job:
    id: str
    output_format: str
    job_dir: Path
    quality: str = "1080"
    title: str = "Processing..."
    status: JobStatus = "queued"
    stage: JobStage = "downloading"
    progress: float = 0.0
    error: str | None = None
    report: dict | None = None
    output_path: Path | None = None
    output_filename: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    stage_started_at: float = field(default_factory=time.time)
    speed: str | None = None
    eta_seconds: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)


def _fmt_rate(bytes_per_sec: float) -> str:
    mb = bytes_per_sec / (1024 * 1024)
    return f"{mb:.1f} MB/s" if mb >= 1 else f"{bytes_per_sec / 1024:.0f} KB/s"


def estimate_output_bytes(plan: Plan, info: MediaInfo, source_bytes: int) -> int:
    """Rough upper estimate of the output size, used to fail early when the disk is too small."""
    dur = max(info.duration, 1.0)
    fps = parse_rate(info.target_fps) or 30.0
    w = plan.out_width or info.width or 1920
    h = plan.out_height or info.height or 1080
    pixels_per_sec = w * h * fps
    if plan.output_format == "mp3":
        return int(320_000 / 8 * dur)
    if plan.output_format == "wav":
        return int(48_000 * 3 * max(info.channels or 2, 2) * dur)
    if plan.output_format == "mov":  # ProRes 422 ≈ 2.4 bits/pixel + PCM 24-bit
        return int(pixels_per_sec * 2.4 / 8 * dur + 48_000 * 3 * 2 * dur)
    if plan.video_action == "copy":
        return int(source_bytes * 1.05)
    return int(pixels_per_sec * 0.2 / 8 * dur + 40_000 * dur)  # H.264 CRF 18 ≈ 0.2 bits/pixel


def _format_fps_display(info: MediaInfo) -> str | None:
    if not info.has_video:
        return None
    rate = info.avg_frame_rate or info.r_frame_rate or ""
    named = {"24000/1001": "23.976", "30000/1001": "29.97", "60000/1001": "59.94"}
    if rate in named:
        return f"{named[rate]} fps CFR"
    val = parse_rate(rate)
    if val is None:
        return None
    if abs(val - round(val)) < 0.01:
        return f"{int(round(val))} fps CFR"
    return f"{val:.2f} fps CFR"


def _format_codec_summary(fmt: str, info: MediaInfo) -> str:
    sr_khz = f"{info.sample_rate / 1000:g} kHz" if info.sample_rate else "48 kHz"
    if fmt == "mp4":
        return f"H.264/AAC {sr_khz}" if info.has_audio else "H.264 (video only)"
    if fmt == "mov":
        return f"ProRes 422/PCM 24-bit {sr_khz}" if info.has_audio else "ProRes 422 (video only)"
    if fmt == "mp3":
        return f"MP3 320 kbps {sr_khz}"
    return f"WAV PCM 24-bit {sr_khz}"


def _build_report(
    output_path: Path,
    fmt: str,
    plan: Plan,
    validation: ValidationResult,
    timings: dict[str, float],
) -> dict:
    out_info = validation.output_info
    assert out_info is not None
    return {
        "filename": output_path.name,
        "size_bytes": output_path.stat().st_size,
        "duration": round(out_info.duration, 2),
        "width": out_info.width,
        "height": out_info.height,
        "fps": _format_fps_display(out_info),
        "video_codec": out_info.video_codec,
        "audio_codec": out_info.audio_codec,
        "sample_rate": out_info.sample_rate,
        "codec_summary": _format_codec_summary(fmt, out_info),
        "mode": plan.mode,
        "video_action": plan.video_action,
        "audio_action": plan.audio_action,
        "encoder": plan.encoder_label,
        "timings": {k: round(v, 1) for k, v in timings.items()},
        "fixes": plan.fixes,
        "checks": [
            {"name": c.name, "passed": c.passed, "message": c.message}
            for c in validation.checks
        ],
        "checks_passed": sum(1 for c in validation.checks if c.passed),
        "checks_total": len(validation.checks),
    }


class JobManager:
    """Thread-safe in-memory job manager backed by ThreadPoolExecutor."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(
            max_workers=settings.max_workers,
            thread_name_prefix="media-job",
        )
        self._stop_event = threading.Event()
        self._cleanup_thread: threading.Thread | None = None
        self.encoders = EncoderCache(settings.ffmpeg_path, settings.video_encoder)

    def start(self) -> None:
        self._settings.work_dir.mkdir(parents=True, exist_ok=True)
        self.cleanup_expired()
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop,
            daemon=True,
            name="job-ttl-cleanup",
        )
        self._cleanup_thread.start()
        # Detect the GPU encoder in the background so the first job doesn't wait for it.
        threading.Thread(target=self.encoders.get, daemon=True, name="encoder-detect").start()

    def shutdown(self) -> None:
        self._stop_event.set()
        with self._lock:
            for job in self._jobs.values():
                job.cancel_event.set()
        if self._cleanup_thread is not None:
            self._cleanup_thread.join(timeout=2.0)
        self._executor.shutdown(wait=os.getenv("DESKTOP_MODE") == "1", cancel_futures=True)

    def _cleanup_loop(self) -> None:
        while not self._stop_event.wait(_CLEANUP_INTERVAL_SECONDS):
            try:
                self.cleanup_expired()
            except Exception:
                logger.exception("Error during TTL cleanup sweep")

    def cleanup_expired(self) -> int:
        """Delete job folders and in-memory jobs older than JOB_TTL_MIN."""
        work_dir = self._settings.work_dir
        if not work_dir.is_dir():
            return 0
        cutoff = time.time() - (self._settings.job_ttl_min * 60.0)
        removed = 0

        with self._lock:
            active_ids = {
                jid for jid, job in self._jobs.items() if job.status in {"queued", "running"}
            }
            expired_ids = [
                jid
                for jid, job in self._jobs.items()
                if jid not in active_ids and (job.finished_at or job.created_at) < cutoff
            ]
            for jid in expired_ids:
                self._jobs.pop(jid, None)

        for entry in work_dir.iterdir():
            if not entry.is_dir() or entry.name in active_ids:
                continue
            try:
                if entry.stat().st_mtime < cutoff:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed += 1
            except OSError:
                logger.warning("Could not inspect or remove expired work dir %s", entry)
        return removed

    def create_job_dir(self) -> tuple[str, Path]:
        job_id = str(uuid.uuid4())
        job_dir = self._settings.work_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        return job_id, job_dir

    def submit_url_job(self, fmt: str, url: str, quality: str = "1080") -> Job:
        job_id, job_dir = self.create_job_dir()
        job = Job(id=job_id, output_format=fmt, job_dir=job_dir, quality=parse_quality(quality),
                  title=url, stage="downloading")
        with self._lock:
            self._jobs[job_id] = job
        self._executor.submit(self._run_job, job_id, url=url, source_path=None)
        return job

    def submit_upload_job(
        self, job_id: str, job_dir: Path, fmt: str, source_path: Path, title: str,
        quality: str = "source", *, source_is_temporary: bool = True,
    ) -> Job:
        job = Job(id=job_id, output_format=fmt, job_dir=job_dir, quality=parse_quality(quality),
                  title=title, stage="inspecting")
        with self._lock:
            self._jobs[job_id] = job
        self._executor.submit(
            self._run_job, job_id, url=None, source_path=source_path,
            source_is_temporary=source_is_temporary,
        )
        return job

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            if job.status in {"queued", "running"}:
                job.cancel_event.set()
                if job.status == "queued":
                    job.status = "cancelled"
                    job.finished_at = time.time()
            return True

    def get_job_snapshot(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {
                "id": job.id,
                "status": job.status,
                "stage": job.stage,
                "progress": round(job.progress, 1),
                "title": job.title,
                "quality": job.quality,
                "speed": job.speed,
                "eta_seconds": round(job.eta_seconds) if job.eta_seconds is not None else None,
                "elapsed_seconds": round(time.time() - job.created_at, 1),
                "error": job.error,
                "report": job.report,
            }

    def get_download_target(self, job_id: str) -> tuple[JobStatus, Path | None, str | None] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return job.status, job.output_path, job.output_filename

    def _update(self, job_id: str, **fields: object) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            if "stage" in fields and fields["stage"] != job.stage:
                job.stage_started_at = time.time()
                job.speed = None
                job.eta_seconds = None
            for key, value in fields.items():
                setattr(job, key, value)

    def _check_cancel(self, job: Job) -> None:
        if job.cancel_event.is_set():
            raise JobCancelled()

    def _check_disk(self, job_dir: Path, needed: int) -> None:
        free = shutil.disk_usage(job_dir).free
        if free < needed + _DISK_HEADROOM_BYTES:
            raise DiskSpaceError(
                f"Not enough disk space: this needs about {needed / 1024**3:.1f} GB, "
                f"only {free / 1024**3:.1f} GB free. Free some space or pick a lower quality / MP4."
            )

    def _run_job(
        self, job_id: str, url: str | None, source_path: Path | None, *,
        source_is_temporary: bool = True,
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status == "cancelled":
                return
            fmt, job_dir, title, quality = job.output_format, job.job_dir, job.title, job.quality
            cancel_event = job.cancel_event
        max_short = QUALITY_LIMITS[quality]
        timings: dict[str, float] = {}
        download_info: dict | None = None

        try:
            self._update(job_id, status="running")

            # 1. Acquire
            if url is not None:
                t0 = time.monotonic()
                self._update(job_id, stage="downloading", progress=0.0)

                def _dl_stats(speed: float | None, eta: float | None) -> None:
                    self._update(
                        job_id,
                        speed=_fmt_rate(speed) if speed else None,
                        eta_seconds=float(eta) if eta is not None else None,
                    )

                acquired = download_url(
                    url=url,
                    job_dir=job_dir,
                    settings=self._settings,
                    on_progress=lambda pct: self._update(job_id, progress=pct),
                    on_title=lambda t: self._update(job_id, title=t),
                    output_format=fmt,
                    max_short=max_short,
                    on_stats=_dl_stats,
                    cancel_event=cancel_event,
                )
                src_path = acquired.source_path
                title = acquired.title
                self._update(job_id, title=title, progress=100.0)
                timings["download"] = time.monotonic() - t0
                download_info = {
                    "format_id": acquired.format_id,
                    "megabytes": round(acquired.downloaded_bytes / 1024**2, 1),
                    "mb_per_s": round(acquired.downloaded_bytes / 1024**2 / max(timings["download"], 0.1), 2),
                    "js_challenge_failed": acquired.js_challenge_failed,
                }
            else:
                assert source_path is not None
                src_path = source_path
            self._check_cancel(job)

            # 2. Inspect
            self._update(job_id, stage="inspecting", progress=0.0)
            info = probe_file(src_path, ffprobe_path=self._settings.ffprobe_path)
            self._update(job_id, progress=100.0)

            # 3. Decide + Convert
            plan = build_plan(info, fmt, quality=quality)
            if fmt == "mp4" and plan.video_action == "encode":
                encoder = self.encoders.get().encoder
                if encoder is not LIBX264:
                    plan = build_plan(info, fmt, quality=quality, encoder=encoder)
            self._check_disk(job_dir, estimate_output_bytes(plan, info, src_path.stat().st_size))

            safe_stem = sanitize_title(title)
            output_filename = f"{safe_stem}{plan.output_ext}"
            output_path = job_dir / output_filename
            if output_path.resolve() == src_path.resolve():
                output_path = job_dir / f"{safe_stem}_ready{plan.output_ext}"

            t0 = time.monotonic()
            self._update(job_id, stage="converting", progress=0.0)
            duration = info.duration

            def _conv_progress(pct: float) -> None:
                self._update(job_id, progress=pct)

            def _conv_speed(speed: float) -> None:
                with self._lock:
                    j = self._jobs.get(job_id)
                    if j is None:
                        return
                    j.speed = f"{speed:.1f}× realtime"
                    if speed > 0 and duration > 0:
                        j.eta_seconds = duration * (1 - j.progress / 100.0) / speed

            convert_media(
                input_path=src_path,
                output_path=output_path,
                plan=plan,
                duration=duration,
                on_progress=_conv_progress,
                ffmpeg_path=self._settings.ffmpeg_path,
                on_speed=_conv_speed,
                cancel_event=cancel_event,
            )
            timings["convert"] = time.monotonic() - t0

            # 4. Validate
            self._update(job_id, stage="validating", progress=0.0)
            expected = (
                (plan.out_width, plan.out_height)
                if plan.out_width and plan.out_height else None
            )
            validation = validate_output(
                output_path=output_path,
                source_info=info,
                output_format=fmt,
                ffprobe_path=self._settings.ffprobe_path,
                expected_size=expected,
            )
            if not validation.passed:
                self._update(
                    job_id,
                    status="error",
                    error=validation.error or "Output validation failed.",
                    finished_at=time.time(),
                )
                return

            # Release scratch space after validation.
            if source_is_temporary and src_path.resolve() != output_path.resolve():
                src_path.unlink(missing_ok=True)

            with self._lock:
                timings["total"] = time.time() - self._jobs[job_id].created_at
            report = _build_report(output_path, fmt, plan, validation, timings)
            report["download"] = download_info
            # One line per job in converter.log: the evidence for "why was this slow?".
            logger.info(
                "Job %s done: format=%s quality=%s video=%s encoder=%s timings=%s download=%s",
                job_id, fmt, quality, plan.video_action, plan.encoder_label,
                report["timings"], download_info,
            )
            self._update(
                job_id,
                status="done",
                stage="done",
                progress=100.0,
                output_path=output_path,
                output_filename=output_filename,
                report=report,
                speed=None,
                eta_seconds=None,
                finished_at=time.time(),
            )
        except (JobCancelled, AcquireCancelled, ConvertCancelled):
            self._update(job_id, status="cancelled", error="Cancelled.", finished_at=time.time())
            shutil.rmtree(job_dir, ignore_errors=True)
        except (AcquireError, ProbeError, PresetError, ConvertError, DiskSpaceError) as exc:
            self._update(job_id, status="error", error=str(exc), finished_at=time.time())
        except Exception as exc:
            logger.exception("Unexpected error processing job %s", job_id)
            self._update(
                job_id, status="error", error=f"Unexpected error: {exc}", finished_at=time.time()
            )
