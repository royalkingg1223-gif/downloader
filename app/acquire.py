"""Media acquisition via yt-dlp URL download or streamed file upload."""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import yt_dlp
from fastapi import UploadFile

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


def friendly_ytdlp_error(exc: Exception) -> str:
    """Map yt-dlp exceptions to concise user-friendly messages."""
    msg = str(exc)
    lower = msg.lower()
    if "private video" in lower or "video is private" in lower:
        return "This video is private and cannot be downloaded."
    if "sign in to confirm" in lower or "not a bot" in lower or "use --cookies" in lower:
        return "YouTube asked to sign in to confirm you're not a bot. Try another link or upload the file directly."
    if "sign in to confirm your age" in lower or "age-restricted" in lower:
        return "This video is age-restricted and requires sign-in."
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
    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        logger.debug("yt-dlp warning: %s", msg)

    def error(self, msg: str) -> None:
        logger.warning("yt-dlp error: %s", msg)


def download_url(
    url: str,
    job_dir: Path,
    settings: Settings,
    on_progress: Callable[[float], None] | None = None,
    on_title: Callable[[str], None] | None = None,
) -> AcquiredMedia:
    """Download media from a URL into job_dir using yt-dlp."""
    job_dir.mkdir(parents=True, exist_ok=True)
    reported_title = False

    def _progress_hook(d: dict) -> None:
        nonlocal reported_title
        info_dict = d.get("info_dict") or {}
        if not reported_title and on_title and info_dict.get("title"):
            on_title(str(info_dict["title"]))
            reported_title = True

        status = d.get("status")
        if status == "downloading" and on_progress is not None:
            downloaded = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total > 0:
                pct = max(0.0, min(99.0, (downloaded / total) * 100.0))
                on_progress(round(pct, 1))
        elif status == "finished" and on_progress is not None:
            on_progress(99.0)

    ydl_opts: dict = {
        "format": "bv*[dynamic_range=SDR]+ba/bv*+ba/b",
        "format_sort": ["res", "fps", "vcodec:h264", "acodec:m4a"],
        "merge_output_format": "mkv",
        "noplaylist": True,
        "restrictfilenames": True,
        "outtmpl": str(job_dir / "source.%(ext)s"),
        "js_runtimes": settings.js_runtimes,
        "progress_hooks": [_progress_hook],
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _YtdlpLogger(),
    }
    ffmpeg_loc = _resolve_ffmpeg_location(settings.ffmpeg_path)
    if ffmpeg_loc:
        ydl_opts["ffmpeg_location"] = ffmpeg_loc

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                raise AcquireError("Could not extract media information from this URL.")
            title = str(info.get("title") or "media")
            if on_title and not reported_title:
                on_title(title)
            downloaded_path = _find_downloaded_file(job_dir, info, ydl)
    except AcquireError:
        raise
    except Exception as exc:
        logger.exception("yt-dlp failed for %s", url)
        raise AcquireError(friendly_ytdlp_error(exc)) from exc

    if downloaded_path is None or not downloaded_path.is_file():
        raise AcquireError("Download finished, but output file was not found.")

    if on_progress is not None:
        on_progress(100.0)

    return AcquiredMedia(source_path=downloaded_path, title=title)


async def save_upload(upload_file: UploadFile, job_dir: Path, max_bytes: int) -> AcquiredMedia:
    """Stream an uploaded file to disk in chunks without loading it all into memory."""
    job_dir.mkdir(parents=True, exist_ok=True)
    raw_name = upload_file.filename or "upload.bin"
    raw_ext = Path(raw_name).suffix.lower()
    safe_ext = re.sub(r"[^.a-z0-9]", "", raw_ext)
    if not safe_ext or not safe_ext.startswith(".") or len(safe_ext) > 12:
        safe_ext = ".bin"

    target = job_dir / f"source{safe_ext}"
    total_bytes = 0
    try:
        with target.open("wb") as out:
            while True:
                chunk = await upload_file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise UploadTooLargeError(
                        f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit."
                    )
                out.write(chunk)
    except UploadTooLargeError:
        target.unlink(missing_ok=True)
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise AcquireError(f"Failed to read uploaded file: {exc}") from exc
    finally:
        await upload_file.close()

    if total_bytes == 0:
        target.unlink(missing_ok=True)
        raise AcquireError("Uploaded file is empty.")

    title = Path(raw_name).stem or "upload"
    return AcquiredMedia(source_path=target, title=title)
