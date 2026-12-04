# Build Prompt — Editor-Ready Media Downloader (v1)

> Paste everything below the line into Antigravity (Agent mode, planning on, highest reasoning).
> The agent must also read `AGENTS.md` and `docs/superpowers/specs/2026-12-05-media-downloader-design.md`.

---

You are building **v1 of "Editor-Ready Media Downloader"**, a small local web app, in this repository.
Read `AGENTS.md` and `docs/superpowers/specs/2026-12-05-media-downloader-design.md` first. They are the
source of truth. If this prompt and the spec disagree, this prompt wins. Do not add features that
are not listed here.

## 1. What it does (one sentence)
User pastes a URL (YouTube or any yt-dlp-supported site) **or** uploads a video/audio file, picks
**MP4, MOV, MP3 or WAV**, and downloads a file that imports into **Adobe Premiere Pro** (primary)
and **DaVinci Resolve** with no codec errors, no missing audio and no audio/video drift.

## 2. Hard constraints
- Python 3.13, **FastAPI** + Uvicorn. Frontend: **plain HTML + CSS + vanilla JS** (no React, no
  build step, no Tailwind, no CDN JS). Google Fonts link for Inter + JetBrains Mono is allowed.
- External tools: **FFmpeg + FFprobe** (system binaries, found on PATH or via `FFMPEG_PATH` /
  `FFPROBE_PATH` env vars) and **yt-dlp used as a Python library** (`pip install "yt-dlp[default]"`).
- No database, no accounts, no playlists, no trimming/editing, no analytics, no external services.
- Windows 11 first (dev machine), must also run on Linux (Docker).
- Never use `shell=True`. Always pass argument lists to `subprocess`. Never build commands by
  string concatenation with user input.
- Server binds to `127.0.0.1:8000` by default; `HOST`/`PORT` env vars override (for LAN/VPS later).

## 3. File layout (create exactly this)
```
app/
  __init__.py
  main.py         # FastAPI app, routes, static files, startup checks
  config.py       # env-driven settings (paths, limits, concurrency, TTL)
  jobs.py         # in-memory job store, ThreadPoolExecutor(max_workers=2), TTL cleanup
  acquire.py      # yt-dlp download + upload save
  probe.py        # ffprobe wrapper -> MediaInfo dataclass, VFR detection, fps snapping
  presets.py      # pure functions: (MediaInfo, format) -> Plan (copy|transcode) + ffmpeg args
  convert.py      # runs ffmpeg with -progress pipe:1, reports %
  validate.py     # ffprobe the output, returns list of checks (pass/fail + message)
static/
  index.html
  styles.css
  app.js
tests/
  conftest.py     # generates synthetic test clips with ffmpeg lavfi into a tmp dir
  test_probe.py
  test_presets.py
  test_pipeline.py
requirements.txt
run.py            # `python run.py` starts uvicorn
Dockerfile
README.md
```

## 4. API
| Method | Path | Body / Result |
|---|---|---|
| `GET` | `/api/health` | `{ffmpeg: version, ffprobe: version, ytdlp: version}`; 503 if a tool is missing |
| `POST` | `/api/jobs` | multipart: `format` (mp4/mov/mp3/wav) + either `url` or `file` → `{id}` |
| `GET` | `/api/jobs/{id}` | `{status, stage, progress, title, error, report}` |
| `GET` | `/api/jobs/{id}/download` | the output file, `Content-Disposition: attachment` |

- `status`: `queued | running | done | error`. `stage`: `downloading | inspecting | converting | validating | done`.
- `progress`: 0–100 for the current stage.
- URL must be `http`/`https`. Reject everything else with 400.
- Upload limit `MAX_UPLOAD_MB` (default 4096). Stream uploads to disk in chunks; never read the whole file into memory.
- Every job gets its own folder `WORK_DIR/<uuid>/`. Delete job folders older than `JOB_TTL_MIN`
  (default 60) with a background sweep every 5 min, and on startup.
- Output filename: sanitized source title (max 80 chars, ASCII-safe) + extension, e.g. `My_Video.mp4`.

## 5. Pipeline (exact behaviour)

### 5.1 Acquire
- **URL** → `yt_dlp.YoutubeDL` with:
  - `format`: `"bv*[dynamic_range=SDR]+ba/bv*+ba/b"` (avoid HDR: it washes out in Premiere without tone-mapping)
  - `format_sort`: `["res", "fps", "vcodec:h264", "acodec:m4a"]` (max quality; prefer H.264/AAC on ties so we can stream-copy)
  - `merge_output_format`: `"mkv"` (accepts any codec mix; we convert afterwards)
  - `noplaylist: True`, `restrictfilenames: True`, `ffmpeg_location` from config, `outtmpl` inside the job folder
  - `progress_hooks` → update job progress from `downloaded_bytes / total_bytes(_estimate)`
  - YouTube needs a JavaScript runtime for some extraction (yt-dlp "EJS"). `yt-dlp[default]` installs
    the solver scripts; a runtime (Deno, or Node which is installed on the dev PC) must be available.
    Check the current yt-dlp docs/wiki for the exact option to enable Node and wire it in config.
  - Map yt-dlp errors to friendly messages (private/unavailable video, "sign in to confirm you're not a bot",
    unsupported URL, network error).
- **Upload** → save as `source.<original-ext>` in the job folder.

### 5.2 Inspect (`probe.py`)
Run `ffprobe -v error -print_format json -show_format -show_streams <file>`. Build `MediaInfo`:
container, duration, first video stream (codec, profile, pix_fmt, width, height, r_frame_rate,
avg_frame_rate, color_transfer, rotation), first audio stream (codec, sample_rate, channels), and flags:
- `has_video` (ignore attached pictures / cover art: `disposition.attached_pic == 1`)
- `has_audio`
- `is_vfr`: true if `r_frame_rate` and `avg_frame_rate` differ by more than 0.5%, or either is `0/0`
- `target_fps`: `avg_frame_rate` snapped to the nearest of
  `23.976 (24000/1001), 24, 25, 29.97 (30000/1001), 30, 50, 59.94 (60000/1001), 60` if within 2%;
  otherwise rounded to the nearest integer, clamped to 1–120. Always store it as a rational string.

### 5.3 Decide + convert (`presets.py`, `convert.py`)
Common ffmpeg prefix: `ffmpeg -hide_banner -nostdin -y -i <in> -progress pipe:1 -nostats`.
Map only the first video and first audio stream (`-map 0:v:0 -map 0:a:0?`), drop subtitles/data/cover art.

**MP4 (default)**
- **Stream copy** (`-c copy -movflags +faststart`) ONLY if all true: video is h264 with pix_fmt yuv420p,
  not VFR, even width/height, audio is aac at 48000 Hz (or no audio). Record "No re-encode needed".
- Otherwise transcode:
  `-c:v libx264 -preset medium -crf 18 -profile:v high -pix_fmt yuv420p`
  `-vf scale=trunc(iw/2)*2:trunc(ih/2)*2` `-fps_mode cfr -r <target_fps>`
  `-c:a aac -b:a 320k -ar 48000 -ac 2 -af aresample=async=1:first_pts=0`
  `-movflags +faststart`
- Record every fix in the report, e.g. "Variable frame rate → constant 29.97 fps",
  "VP9 → H.264", "Opus → AAC 48 kHz", "44.1 kHz → 48 kHz", "Odd size 1279×719 → 1278×718".

**MOV (ProRes for editing)** — always transcode:
`-c:v prores_ks -profile:v 2 -vendor apl0 -pix_fmt yuv422p10le -fps_mode cfr -r <target_fps>`
`-c:a pcm_s24le -ar 48000 -af aresample=async=1:first_pts=0`

**MP3**: `-vn -c:a libmp3lame -b:a 320k -ar 48000` (error "This file has no audio" if none).
**WAV**: `-vn -c:a pcm_s24le -ar 48000` (same error rule).

**No audio in source** for MP4/MOV → produce video-only file and add report line "Source has no audio".
**No video** in source for MP4/MOV → error "This file has no video. Choose MP3 or WAV."

Progress: parse `out_time_us` (or `out_time_ms`, which is also microseconds) from `-progress pipe:1`, divided by
the source duration. Keep the last 40 lines of stderr; on failure, show a short friendly
message and log the full stderr server-side.

### 5.4 Validate (`validate.py`)
ffprobe the output and check:
1. File exists and size > 0.
2. Expected streams present (video for MP4/MOV, audio when source had audio).
3. Codecs as expected (h264/aac, prores/pcm_s24le, mp3, pcm_s24le).
4. Audio sample rate is 48000.
5. Video is CFR (`r_frame_rate == avg_frame_rate` within 0.5%).
6. Duration within max(0.5 s, 1%) of the source duration.
7. A/V start offset: |video start_time − audio start_time| < 0.05 s.
Any failure → job `error` with the failing check. All checks are listed in the report.

## 6. UI (professional, simple, one screen)
Feel: calm, precise tool (like Linear/Vercel settings pages). Dark theme. No gradients, no emojis,
no stock illustrations, no glassmorphism, no animated backgrounds.

- Colors: background `#0B0C0E`, surface `#141518`, border `#24262B`, text `#ECEDEE`,
  muted `#8A8F98`, accent `#4F8CFF` (buttons, focus ring, progress), success `#3FB950`, error `#F85149`.
- Type: **Inter** (UI, 14/15px base, 600 for headings), **JetBrains Mono** for the technical report.
- Layout: centered column, max-width 640px, 64px from the top, 8px spacing grid, 12px radius cards.

```
  Media Converter
  Editor-ready files for Premiere Pro and DaVinci Resolve.

  ┌─────────────────────────────────────────────────────┐
  │ [ Link ]  Upload                                    │
  │ ┌─────────────────────────────────────────────────┐ │
  │ │ https://youtube.com/watch?v=…                   │ │
  │ └─────────────────────────────────────────────────┘ │
  │  (Upload tab: dashed drop zone "Drop a video or     │
  │   audio file, or browse")                           │
  │                                                     │
  │  Format                                             │
  │  ┌──────────┐┌──────────┐┌──────────┐┌──────────┐   │
  │  │ MP4  ●   ││ MOV      ││ MP3      ││ WAV      │   │
  │  │ H.264    ││ ProRes   ││ 320 kbps ││ 24-bit   │   │
  │  │ any NLE  ││ editing  ││ audio    ││ 48 kHz   │   │
  │  └──────────┘└──────────┘└──────────┘└──────────┘   │
  │                                                     │
  │  [            Convert            ]                  │
  └─────────────────────────────────────────────────────┘

  Running:   Downloading ── Inspecting ── Converting ── Validating
             ███████████░░░░░░░░░░  54%      "Video_Title_…"

  Done card: filename · size · duration · 1920×1080 · 29.97 fps CFR · H.264/AAC 48 kHz
             Fixes applied (mono):  ✓ VP9 → H.264   ✓ Opus → AAC 48 kHz
             Checks (mono):         ✓ 7/7 passed
             [ Download ]   Convert another

  Footer (muted, 12px): Only download media you own or have permission to use.
```
- Format cards are a radio group (keyboard arrows work), MP4 selected by default.
- Convert is disabled until a valid URL or a file is present. Paste in the field auto-trims.
- Drop zone: highlights on drag-over; shows filename + size after selection; accept `video/*,audio/*`
  plus `.mkv,.webm,.mov,.mxf,.flv`.
- Poll `GET /api/jobs/{id}` every 750 ms. Stepper shows done/current/upcoming stages.
- Errors appear inline in a red-bordered card with the friendly message and a "Try again" button.
- On load, call `/api/health`; if a tool is missing, show a banner with the install command.
- Accessible: labels, `aria-live="polite"` on status, visible focus ring, contrast ≥ 4.5:1.
- Works at 375px wide (format cards become a 2×2 grid).

## 7. Tests (pytest) — must all pass
`conftest.py` generates clips with ffmpeg `lavfi` (`testsrc2` + `sine`) into a temp dir:
1. `vp9_opus.webm` — 1280×720, 30 fps, VP9 + Opus 48k, 5 s
2. `vfr.mp4` — H.264 with variable frame rate (drop frames with `select` + `-fps_mode vfr`), AAC 44.1k
3. `ready.mp4` — H.264 yuv420p 1920×1080 25 fps CFR + AAC 48k → MP4 must be **stream copy**
4. `noaudio.mp4` — video only
5. `odd.mkv` — 1279×719, H.264 yuv444p
6. `audio.m4a` — AAC 44.1k, no video

Tests: probe flags (VFR detected on #2, not on #3), fps snapping, plan selection (copy vs transcode),
and end-to-end pipeline for every clip × applicable format → validation passes 100%.
Also test: MP3 on #4 → "no audio" error; MP4 on #6 → "no video" error; bad URL scheme → 400.

## 8. Definition of done
- [ ] `pip install -r requirements.txt` then `python run.py` → app at http://localhost:8000
- [ ] `pytest` green
- [ ] Manual: one real YouTube link → MP4 and MP3 succeed, report shows fixes, file plays
- [ ] Manual: phone video (VFR) upload → MP4 constant frame rate, and MOV ProRes succeeds
- [ ] UI matches section 6 at 1440px and 375px; no console errors
- [ ] `Dockerfile` (python:3.13-slim + apt ffmpeg + nodejs) builds and runs with `HOST=0.0.0.0`
- [ ] `README.md`: setup (winget FFmpeg, pip), run, test, Docker, legal note
- [ ] Commit in small logical steps on branch `build/v1` with clear messages

## 9. Working rules
- Make a short plan first, then build in this order: probe → presets → convert → validate → tests →
  acquire → jobs/API → UI → Docker/README.
- Run tests after each backend module. Do not mark anything done without running it.
- When unsure about an ffmpeg/yt-dlp flag, check the official docs instead of guessing.
- Keep it small: no extra endpoints, settings pages, themes, or libraries beyond FastAPI,
  uvicorn, python-multipart, yt-dlp, pytest, httpx.
