"""Media acquisition via yt-dlp URL download or streamed file upload."""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import yt_dlp
from fastapi import UploadFile
from starlette.concurrency import run_in_threadpool

from app.config import Settings

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1024 * 1024  # 1 MiB streaming chunks


class AcquireError(Exception):
    """Raised when URL validation, yt-dlp download, or upload saving fails."""


class UploadTooLargeError(AcquireError):
    """Raised when an uploaded file exceeds MAX_UPLOAD_MB."""


@dataclass(frozen=True)
class AcquiredMedia:
    source_path: Path
    title: str
    format_id: str | None = None      # yt-dlp format(s) picked, e.g. "137+140"
    downloaded_bytes: int = 0
    js_challenge_failed: bool = False  # YouTube throttles/hides formats when this happens


JS_CHALLENGE_WARNINGS = (
    "no supported javascript runtime",
    "challenge solving failed",
    "some formats may be missing",
)


def js_challenge_failed(warnings: list[str] | tuple[str, ...]) -> bool:
    """True if yt-dlp could not solve YouTube's JavaScript challenge (slow, partial downloads)."""
    return any(needle in w.lower() for w in warnings for needle in JS_CHALLENGE_WARNINGS)


def validate_url(url: str) -> str:
    """Validate that url uses http or https with a valid host, returning the trimmed URL."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Please enter a URL.")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://.")
    return cleaned


def sanitize_title(title: str, fallback: str = "media") -> str:
    """Sanitize a source title into an ASCII-safe filename stem (max 80 chars)."""
    normalized = unicodedata.normalize("NFKD", title or "")
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_only)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_.-")
    if len(cleaned) > 80:
        cleaned = cleaned[:80].rstrip("_.-")
    return cleaned or fallback


RATE_LIMIT_MESSAGE = (
    "YouTube is rate-limiting this network (too many requests). Wait a few hours, "
    "or add YouTube cookies (see README → YouTube cookies)."
)


def friendly_ytdlp_error(
    exc: Exception,
    warnings: list[str] | tuple[str, ...] = (),
    cookies_configured: bool = False,
) -> str:
    """Map yt-dlp exceptions (plus warnings seen during the run) to actionable messages."""
    msg = str(exc)
    lower = msg.lower()
    seen = " ".join(warnings).lower()
    if "http error 429" in lower or "too many requests" in lower or "http error 429" in seen:
        return RATE_LIMIT_MESSAGE
    if "private video" in lower or "video is private" in lower:
        return "This video is private and cannot be downloaded."
    if "sign in to confirm your age" in lower or "age-restricted" in lower:
        return "This video is age-restricted and requires sign-in (add YouTube cookies, see README)."
    if "sign in to confirm" in lower or "not a bot" in lower or "use --cookies" in lower:
        if cookies_configured:
            return (
                "YouTube asked to confirm you're not a bot and rejected the saved cookies. "
                "Export fresh cookies (see README → YouTube cookies)."
            )
        return (
            "YouTube asked to confirm you're not a bot. Add YouTube cookies "
            "(see README → YouTube cookies), or upload the file directly."
        )
    if "video unavailable" in lower or "has been removed" in lower or "does not exist" in lower or "not available" in lower:
        return "This video is unavailable or has been removed."
    if "unsupported url" in lower:
        return "Unsupported URL. This site or link format is not supported."
    if "http error 403" in lower or "403: forbidden" in lower:
        return "Access denied (HTTP 403) while fetching this URL."
    if any(
        needle in lower
        for needle in (
            "timed out",
            "connection",
            "failed to resolve",
            "getaddrinfo",
            "network",
            "unable to download webpage",
            "http error 5",
        )
    ):
        return "Network error while fetching the URL. Check your connection and try again."
    # Strip yt-dlp ERROR: prefix if present
    clean = re.sub(r"^ERROR:\s*", "", msg.strip())
    return clean[:180] if clean else "Download failed."


def _resolve_ffmpeg_location(ffmpeg_path: str | None) -> str | None:
    if not ffmpeg_path:
        return None
    p = Path(ffmpeg_path)
    if p.is_file():
        return str(p.parent)
    return ffmpeg_path


def _find_downloaded_file(job_dir: Path, info: dict, ydl: yt_dlp.YoutubeDL) -> Path | None:
    for item in info.get("requested_downloads") or []:
        fp = item.get("filepath")
        if fp and Path(fp).is_file():
            return Path(fp)

    prepared = Path(ydl.prepare_filename(info))
    if prepared.is_file():
        return prepared
    mkv_candidate = prepared.with_suffix(".mkv")
    if mkv_candidate.is_file():
        return mkv_candidate

    for candidate in sorted(job_dir.iterdir()):
        if (
            candidate.is_file()
            and candidate.name.startswith("source.")
            and not candidate.name.endswith((".part", ".ytdl"))
        ):
            return candidate
    return None


class _YtdlpLogger:
    """Forwards yt-dlp output to our log and remembers warnings (a 429 only shows up there)."""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        self.warnings.append(msg)
        logger.warning("yt-dlp warning: %s", msg)

    def error(self, msg: str) -> None:
        logger.warning("yt-dlp error: %s", msg)


class AcquireCancelled(AcquireError):
    """Raised when the job was cancelled during download."""


def select_formats(output_format: str, max_short: int | None) -> tuple[str, list[str]]:
    """yt-dlp (format, format_sort) for the job.

    Audio formats download audio only. Video formats take the highest resolution up to the
    quality cap ("res" = short side, so vertical videos work), keep the source frame rate,
    and among equal options prefer H.264 + AAC: then the video can be copied, not re-encoded.
    HDR variants are avoided (they need tone-mapping and look washed out in editors).
    """
    if output_format in {"mp3", "wav"}:
        return "ba/b", ["acodec", "abr"]
    res = f"res:{max_short}" if max_short else "res"
    return (
        "bv*[dynamic_range=SDR]+ba/bv*+ba/b",
        [res, "fps", "vcodec:h264", "acodec:aac"],
    )


COOKIE_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")


def cookies_allowed_for(url: str) -> bool:
    """Signed-in cookies are only ever sent for YouTube links, never for arbitrary sites."""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    return any(host == h or host.endswith("." + h) for h in COOKIE_HOSTS)


def build_ydl_opts(
    settings: Settings,
    job_dir: Path,
    output_format: str,
    max_short: int | None,
    progress_hook: Callable[[dict], None] | None,
    ytdlp_logger: _YtdlpLogger,
    url: str = "",
) -> dict:
    fmt, sort = select_formats(output_format, max_short)
    opts: dict = {
        "format": fmt,
        "format_sort": sort,
        "merge_output_format": "mkv",
        "noplaylist": True,
        "playlistend": 1,  # a pure playlist link must never download dozens of videos
        "restrictfilenames": True,
        "outtmpl": str(job_dir / "source.%(ext)s"),
        "js_runtimes": settings.js_runtimes,
        "progress_hooks": [progress_hook] if progress_hook else [],
        "concurrent_fragment_downloads": 4,
        "retries": 3,
        "fragment_retries": 5,
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "logger": ytdlp_logger,
    }
    ffmpeg_loc = _resolve_ffmpeg_location(settings.ffmpeg_path)
    if ffmpeg_loc:
        opts["ffmpeg_location"] = ffmpeg_loc
    if cookies_allowed_for(url):
        if settings.cookies_mode == "file":
            opts["cookiefile"] = str(settings.cookies_file)
        elif settings.cookies_mode == "browser":
            opts["cookiesfrombrowser"] = settings.cookies_from_browser
    return opts


def download_url(
    url: str,
    job_dir: Path,
    settings: Settings,
    on_progress: Callable[[float], None] | None = None,
    on_title: Callable[[str], None] | None = None,
    output_format: str = "mp4",
    max_short: int | None = 1080,
    on_stats: Callable[[float | None, float | None], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> AcquiredMedia:
    """Download media from a URL into job_dir using yt-dlp.

    on_stats(speed_bytes_per_sec, eta_seconds) is called while downloading.
    """
    job_dir.mkdir(parents=True, exist_ok=True)
    reported_title = False
    # yt-dlp downloads video and audio as separate files; track progress across both.
    finished_bytes = 0.0

    def _progress_hook(d: dict) -> None:
        nonlocal reported_title, finished_bytes
        if cancel_event is not None and cancel_event.is_set():
            raise yt_dlp.utils.DownloadCancelled("Cancelled by user")
        info_dict = d.get("info_dict") or {}
        if not reported_title and on_title and info_dict.get("title"):
            on_title(str(info_dict["title"]))
            reported_title = True

        status = d.get("status")
        if status == "downloading":
            downloaded = float(d.get("downloaded_bytes") or 0)
            total = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
            if on_progress is not None and total > 0:
                # Video file first, then the (much smaller) audio file: stays monotonic.
                overall = (finished_bytes + downloaded) / (finished_bytes + total) * 100.0
                on_progress(round(max(0.0, min(99.0, overall)), 1))
            if on_stats is not None:
                on_stats(d.get("speed"), d.get("eta"))
        elif status == "finished":
            finished_bytes += float(d.get("total_bytes") or d.get("downloaded_bytes") or 0)
            if on_progress is not None:
                on_progress(99.0)

    ytdlp_logger = _YtdlpLogger()
    ydl_opts = build_ydl_opts(
        settings, job_dir, output_format, max_short, _progress_hook, ytdlp_logger, url=url
    )

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                raise AcquireError("Could not extract media information from this URL.")
            if info.get("_type") == "playlist" or info.get("entries") is not None:
                raise AcquireError("This link is a playlist. Paste a single video link.")
            title = str(info.get("title") or "media")
            if on_title and not reported_title:
                on_title(title)
            downloaded_path = _find_downloaded_file(job_dir, info, ydl)
    except AcquireError:
        raise
    except Exception as exc:
        if cancel_event is not None and cancel_event.is_set():
            raise AcquireCancelled("Cancelled.") from exc
        logger.exception("yt-dlp failed for %s", url)
        raise AcquireError(
            friendly_ytdlp_error(
                exc,
                warnings=ytdlp_logger.warnings,
                cookies_configured=settings.cookies_mode in {"file", "browser"},
            )
        ) from exc

    if downloaded_path is None or not downloaded_path.is_file():
        raise AcquireError("Download finished, but output file was not found.")

    if on_progress is not None:
        on_progress(100.0)

    challenge_failed = js_challenge_failed(ytdlp_logger.warnings)
    if challenge_failed:
        logger.warning("YouTube JavaScript challenge failed; download may be throttled (runtimes: %s)",
                       settings.js_runtimes)
    return AcquiredMedia(
        source_path=downloaded_path,
        title=title,
        format_id=str(info.get("format_id") or "") or None,
        downloaded_bytes=int(finished_bytes),
        js_challenge_failed=challenge_failed,
    )


async def save_upload(upload_file: UploadFile, job_dir: Path, max_bytes: int) -> AcquiredMedia:
    """Stream an uploaded file to disk in chunks without loading it all into memory."""
    job_dir.mkdir(parents=True, exist_ok=True)
    raw_name = upload_file.filename or "upload.bin"
    raw_ext = Path(raw_name).suffix.lower()
    safe_ext = re.sub(r"[^.a-z0-9]", "", raw_ext)
    if not safe_ext or not safe_ext.startswith(".") or len(safe_ext) > 12:
        safe_ext = ".bin"

    target = job_dir / f"source{safe_ext}"

    def _copy_upload() -> None:
        total_bytes = 0
        with target.open("wb") as out:
            while chunk := upload_file.file.read(CHUNK_SIZE):
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise UploadTooLargeError(
                        f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit."
                    )
                out.write(chunk)
        if total_bytes == 0:
            raise AcquireError("Uploaded file is empty.")

    try:
        # Multipart files are already spooled by Starlette. Copy them in one worker
        # so large uploads do not require a thread-pool dispatch for every read and write.
        await run_in_threadpool(_copy_upload)
    except AcquireError:
        target.unlink(missing_ok=True)
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise AcquireError(f"Failed to read uploaded file: {exc}") from exc
    finally:
        await upload_file.close()

    title = Path(raw_name).stem or "upload"
    return AcquiredMedia(source_path=target, title=title)
