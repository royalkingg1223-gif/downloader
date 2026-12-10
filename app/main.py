"""FastAPI application, API routes, health checks, and static asset serving."""

from __future__ import annotations

from app import proc as child_process
import os
import subprocess
from functools import lru_cache
from app import __version__
from app.security import DesktopGuard
from contextlib import asynccontextmanager

import yt_dlp.version
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.acquire import AcquireError, UploadTooLargeError, save_upload, validate_url
from app.config import STATIC_DIR, Settings, load_settings
from app.jobs import JobManager
from app.presets import SUPPORTED_FORMATS, PresetError, parse_quality

_MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
}


def _probe_tool_version(binary_path: str | None) -> str | None:
    if not binary_path:
        return None
    try:
        proc = child_process.run(
            [binary_path, "-version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    first_line = (proc.stdout or "").splitlines()[0:1]
    return first_line[0].strip() if first_line else "unknown"


@lru_cache(maxsize=4)
def js_runtime_status(deno_path: str | None, node_path: str | None) -> str | None:
    """'deno 2.x' / 'node v24' if yt-dlp's JavaScript runtime actually runs, else None.

    Without one, yt-dlp can't solve YouTube's challenges: downloads get throttled to a crawl
    or lose formats. So it is checked by running it, not by finding the file.
    """
    for name, path in (("deno", deno_path), ("node", node_path)):
        if not path:
            continue
        try:
            proc = child_process.run([path, "--version"], capture_output=True, text=True,
                                     timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            first = (proc.stdout or "").strip().splitlines()[:1]
            return first[0].strip() if first else name
    return None


def create_app() -> FastAPI:
    settings: Settings = load_settings()
    manager = JobManager(settings)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        app_instance.state.settings = settings
        app_instance.state.jobs = manager
        manager.start()
        try:
            yield
        finally:
            manager.shutdown()

    app_instance = FastAPI(
        title="Editor-Ready Media Downloader",
        lifespan=lifespan,
        telemetry={"tracing": False, "metrics": False, "logs": False},
    )

    if os.getenv("DESKTOP_MODE") == "1":
        app_instance.add_middleware(DesktopGuard, host=os.environ["DESKTOP_HOST"], token=os.environ["DESKTOP_TOKEN"])

    @app_instance.get("/api/health")
    def health() -> JSONResponse:
        ffmpeg_ver = _probe_tool_version(settings.ffmpeg_path)
        ffprobe_ver = _probe_tool_version(settings.ffprobe_path)
        ytdlp_ver = getattr(yt_dlp.version, "__version__", None)
        missing = [
            name
            for name, val in (
                ("ffmpeg", ffmpeg_ver),
                ("ffprobe", ffprobe_ver),
                ("yt-dlp", ytdlp_ver),
            )
            if not val
        ]
        # Never wait for GPU detection here: the desktop window opens only after health answers.
        enc = manager.encoders.peek() if ffmpeg_ver else None
        payload = {
            "version": __version__,
            "ffmpeg": ffmpeg_ver,
            "ffprobe": ffprobe_ver,
            "ytdlp": ytdlp_ver,
            "js_runtime": js_runtime_status(settings.deno_path, settings.node_path),
            "encoder": enc.encoder.label if enc else ("Detecting…" if ffmpeg_ver else None),
            "encoder_is_gpu": bool(enc and enc.encoder.is_gpu),
            "encoder_hint": enc.hint if enc else None,
            "youtube_cookies": settings.cookies_mode,
        }
        status_code = 503 if missing else 200
        return JSONResponse(status_code=status_code, content=payload)

    @app_instance.post("/api/jobs")
    async def create_job(
        request: Request,
        format: str = Form("mp4"),
        quality: str | None = Form(None),
        url: str | None = Form(None),
        file: UploadFile | None = File(None),
    ) -> dict[str, str]:
        fmt = (format or "").strip().lower()
        if fmt not in SUPPORTED_FORMATS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported format '{format}'. Choose one of: mp4, mov, mp3, wav.",
            )
        try:
            # Links default to 1080p (fast, smooth to edit); uploads keep their resolution.
            q = parse_quality(quality or ("1080" if url else "source"))
        except PresetError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        has_url = bool(url and url.strip())
        has_file = bool(file and file.filename)
        if has_url == has_file:
            raise HTTPException(
                status_code=400,
                detail="Provide either a URL or an uploaded file.",
            )

        job_manager: JobManager = request.app.state.jobs

        if has_url:
            try:
                clean_url = validate_url(url or "")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            job = job_manager.submit_url_job(fmt=fmt, url=clean_url, quality=q)
            return {"id": job.id}

        assert file is not None
        job_id, job_dir = job_manager.create_job_dir()
        try:
            acquired = await save_upload(file, job_dir, settings.max_upload_bytes)
        except UploadTooLargeError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        except AcquireError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        job = job_manager.submit_upload_job(
            job_id=job_id,
            job_dir=job_dir,
            fmt=fmt,
            source_path=acquired.source_path,
            title=acquired.title,
            quality=q,
        )
        return {"id": job.id}

    @app_instance.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, request: Request) -> dict[str, bool]:
        job_manager: JobManager = request.app.state.jobs
        if not job_manager.cancel(job_id):
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"ok": True}

    @app_instance.get("/api/jobs/{job_id}")
    def get_job(job_id: str, request: Request) -> dict:
        job_manager: JobManager = request.app.state.jobs
        snapshot = job_manager.get_job_snapshot(job_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return snapshot

    @app_instance.get("/api/jobs/{job_id}/download")
    def download_job(job_id: str, request: Request) -> FileResponse:
        job_manager: JobManager = request.app.state.jobs
        target = job_manager.get_download_target(job_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        status, output_path, output_filename = target
        if status != "done" or output_path is None or not output_path.is_file():
            raise HTTPException(status_code=409, detail="Output file is not ready for download.")

        media_type = _MEDIA_TYPES.get(output_path.suffix.lower(), "application/octet-stream")
        return FileResponse(
            path=output_path,
            filename=output_filename or output_path.name,
            media_type=media_type,
        )

    if STATIC_DIR.is_dir():
        app_instance.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app_instance.get("/")
        def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    return app_instance


app = create_app()
