# Editor-Ready Media Downloader (v1) — Implementation Plan

**Goal:** Build a local web app (FastAPI + vanilla HTML/CSS/JS + FFmpeg/FFprobe + yt-dlp) that takes a URL or uploaded file and outputs an editor-ready MP4, MOV, MP3, or WAV verified against NLE compatibility checks.

**Spec & Rules:** `docs/ANTIGRAVITY_PROMPT.md` (authoritative), `docs/superpowers/specs/2026-12-05-media-downloader-design.md`, `AGENTS.md`.

**Stack:** Python 3.13, FastAPI, Uvicorn, python-multipart, yt-dlp[default] (with Node EJS runtime), FFmpeg/FFprobe, pytest, httpx.

## Build Order & Verification Milestones

1. **Environment & `app/config.py`**
   - Create `.venv`, install `requirements.txt`, ensure `ffmpeg`/`ffprobe` available on PATH (or via `FFMPEG_PATH`/`FFPROBE_PATH`).
   - Implement `app/config.py`: `Settings` dataclass/helper reading `HOST`, `PORT`, `WORK_DIR`, `MAX_UPLOAD_MB`, `JOB_TTL_MIN`, `FFMPEG_PATH`, `FFPROBE_PATH`, `NODE_PATH` / `YT_DLP_JS_RUNTIMES`, plus binary resolution & version probing.

2. **`app/probe.py` + `tests/conftest.py` + `tests/test_probe.py`**
   - `probe.py`: `MediaInfo` dataclass, `probe_file(path, ffprobe_path)` running `ffprobe -v error -print_format json -show_format -show_streams`.
   - Ignore `disposition.attached_pic == 1` when detecting video stream.
   - `is_vfr`: true when `r_frame_rate` vs `avg_frame_rate` differ by > 0.5% or either is `0/0`.
   - `target_fps`: snap `avg_frame_rate` within 2% of standard rates (`24000/1001`, `24/1`, `25/1`, `30000/1001`, `30/1`, `50/1`, `60000/1001`, `60/1`), else nearest integer clamped 1–120 as rational string.
   - Write synthetic clip fixtures in `tests/conftest.py` (`vp9_opus.webm`, `vfr.mp4`, `ready.mp4`, `noaudio.mp4`, `odd.mkv`, `audio.m4a`) and run `pytest tests/test_probe.py`.

3. **`app/presets.py` + `tests/test_presets.py`**
   - `Plan` dataclass (`mode: "copy" | "transcode"`, `output_ext`, `args`, `fixes`, `error`).
   - Pure function `build_plan(info: MediaInfo, output_format: str) -> Plan` implementing MP4 copy vs transcode, MOV ProRes 422 + PCM 24-bit, MP3 320k, WAV 24-bit, missing-stream errors, and human-readable report fix lines.
   - Run `pytest tests/test_presets.py`.

4. **`app/convert.py` & `app/validate.py` + `tests/test_pipeline.py`**
   - `convert.py`: run `ffmpeg -hide_banner -nostdin -y -i <in> -progress pipe:1 -nostats ... <out>` via `subprocess.Popen` (argument list, no `shell=True`), parse `out_time_us`/`out_time_ms` for progress %, keep rolling 40-line stderr tail for error handling + log full stderr.
   - `validate.py`: run `ffprobe` on output and return list of `CheckResult` for all 7 checks (exists/non-empty, expected streams, expected codecs, 48 kHz audio, CFR, duration tolerance `max(0.5s, 1%)`, A/V start offset `< 0.05s`).
   - Run `pytest tests/test_pipeline.py` across every synthetic clip × applicable format + error cases.

5. **`app/acquire.py`, `app/jobs.py`, `app/main.py`, `run.py`**
   - `acquire.py`: `yt_dlp.YoutubeDL` download with SDR format selection, `format_sort`, `mkv` merge, `noplaylist`, `restrictfilenames`, `js_runtimes` Node config, `progress_hooks`, friendly error mapping; plus streaming chunked upload saving `source.<ext>` enforcing `MAX_UPLOAD_MB`.
   - `jobs.py`: in-memory job store (`ThreadPoolExecutor(max_workers=2)`), `WORK_DIR/<uuid>/` isolation, sanitized ASCII output filename (max 80 chars), startup + 5-min background TTL cleanup.
   - `main.py` & `run.py`: `/api/health`, `/api/jobs`, `/api/jobs/{id}`, `/api/jobs/{id}/download`, static file serving.
   - Add API tests (`bad URL scheme -> 400`, upload/health/job endpoints) and run full `pytest`.

6. **Frontend (`static/index.html`, `static/styles.css`, `static/app.js`)**
   - Dark Linear/Vercel-style single-page UI matching Section 6 spec, accessible controls, keyboard-navigable format radio cards, health banner, dropzone, 750 ms polling stepper, report view, error retry, responsive 1440px & 375px layout.

7. **`Dockerfile`, `README.md`, Manual & Visual Verification**
   - `Dockerfile` (`python:3.13-slim` + `ffmpeg` + `nodejs`), `README.md` with setup/run/test/Docker/legal note.
   - Verify live server, browser UI (1440px and 375px), real YouTube link (MP4 + MP3), VFR clip (MP4 + MOV), and Docker build/verification if Docker is available.
