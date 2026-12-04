"""In-memory job store, ThreadPoolExecutor worker orchestration, and TTL cleanup."""

from __future__ import annotations

import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.acquire import AcquireError, download_url, sanitize_title
from app.config import Settings
from app.convert import ConvertError, convert_media
from app.presets import PresetError, build_plan
from app.probe import MediaInfo, ProbeError, parse_rate, probe_file
from app.validate import ValidationResult, validate_output

logger = logging.getLogger(__name__)

JobStatus = Literal["queued", "running", "done", "error"]
JobStage = Literal["downloading", "inspecting", "converting", "validating", "done"]

_CLEANUP_INTERVAL_SECONDS = 300.0


@dataclass
class Job:
    id: str
    output_format: str
    job_dir: Path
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
    plan_mode: str,
    fixes: list[str],
    validation: ValidationResult,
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
        "mode": plan_mode,
        "fixes": fixes,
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

    def start(self) -> None:
        self._settings.work_dir.mkdir(parents=True, exist_ok=True)
        self.cleanup_expired()
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop,
            daemon=True,
            name="job-ttl-cleanup",
        )
        self._cleanup_thread.start()

    def shutdown(self) -> None:
        self._stop_event.set()
        if self._cleanup_thread is not None:
            self._cleanup_thread.join(timeout=2.0)
        self._executor.shutdown(wait=False, cancel_futures=True)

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
                jid
                for jid, job in self._jobs.items()
                if job.status in {"queued", "running"}
            }
            expired_ids = [
                jid
                for jid, job in self._jobs.items()
                if jid not in active_ids and (job.finished_at or job.created_at) < cutoff
            ]
            for jid in expired_ids:
                self._jobs.pop(jid, None)

        for entry in work_dir.iterdir():
            if not entry.is_dir():
                continue
            if entry.name in active_ids:
                continue
            try:
                mtime = entry.stat().st_mtime
                if mtime < cutoff:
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

    def submit_url_job(self, fmt: str, url: str) -> Job:
        job_id, job_dir = self.create_job_dir()
        job = Job(
            id=job_id,
            output_format=fmt,
            job_dir=job_dir,
            title=url,
            status="queued",
            stage="downloading",
            progress=0.0,
        )
        with self._lock:
            self._jobs[job_id] = job
        self._executor.submit(self._run_job, job_id, url=url, source_path=None)
        return job

    def submit_upload_job(self, job_id: str, job_dir: Path, fmt: str, source_path: Path, title: str) -> Job:
        job = Job(
            id=job_id,
            output_format=fmt,
            job_dir=job_dir,
            title=title,
            status="queued",
            stage="inspecting",
            progress=0.0,
        )
        with self._lock:
            self._jobs[job_id] = job
        self._executor.submit(self._run_job, job_id, url=None, source_path=source_path)
        return job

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
            for key, value in fields.items():
                setattr(job, key, value)

    def _run_job(self, job_id: str, url: str | None, source_path: Path | None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            fmt = job.output_format
            job_dir = job.job_dir
            title = job.title

        try:
            self._update(job_id, status="running")

            # 1. Acquire
            if url is not None:
                self._update(job_id, stage="downloading", progress=0.0)
                acquired = download_url(
                    url=url,
                    job_dir=job_dir,
                    settings=self._settings,
                    on_progress=lambda pct: self._update(job_id, progress=pct),
                    on_title=lambda t: self._update(job_id, title=t),
                )
                src_path = acquired.source_path
                title = acquired.title
                self._update(job_id, title=title, progress=100.0)
            else:
                assert source_path is not None
                src_path = source_path

            # 2. Inspect
            self._update(job_id, stage="inspecting", progress=0.0)
            info = probe_file(src_path, ffprobe_path=self._settings.ffprobe_path)
            self._update(job_id, progress=100.0)

            # 3. Decide + Convert
            plan = build_plan(info, fmt)
            safe_stem = sanitize_title(title)
            output_filename = f"{safe_stem}{plan.output_ext}"
            output_path = job_dir / output_filename
            if output_path.resolve() == src_path.resolve():
                output_path = job_dir / f"{safe_stem}_ready{plan.output_ext}"

            self._update(job_id, stage="converting", progress=0.0)
            convert_media(
                input_path=src_path,
                output_path=output_path,
                plan=plan,
                duration=info.duration,
                on_progress=lambda pct: self._update(job_id, progress=pct),
                ffmpeg_path=self._settings.ffmpeg_path,
            )

            # 4. Validate
            self._update(job_id, stage="validating", progress=0.0)
            validation = validate_output(
                output_path=output_path,
                source_info=info,
                output_format=fmt,
                ffprobe_path=self._settings.ffprobe_path,
            )
            if not validation.passed:
                failed_msg = validation.error or "Output validation failed."
                self._update(
                    job_id,
                    status="error",
                    error=failed_msg,
                    finished_at=time.time(),
                )
                return

            report = _build_report(
                output_path=output_path,
                fmt=fmt,
                plan_mode=plan.mode,
                fixes=plan.fixes,
                validation=validation,
            )
            self._update(
                job_id,
                status="done",
                stage="done",
                progress=100.0,
                output_path=output_path,
                output_filename=output_filename,
                report=report,
                finished_at=time.time(),
            )
        except (AcquireError, ProbeError, PresetError, ConvertError) as exc:
            self._update(
                job_id,
                status="error",
                error=str(exc),
                finished_at=time.time(),
            )
        except Exception as exc:
            logger.exception("Unexpected error processing job %s", job_id)
            self._update(
                job_id,
                status="error",
                error=f"Unexpected error: {exc}",
                finished_at=time.time(),
            )
