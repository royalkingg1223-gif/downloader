# Editor-Ready Media Downloader — Design

## Intent
Paste a link (YouTube or any site yt-dlp supports) or upload a file, pick a format,
get a file that imports cleanly into Premiere Pro (primary), DaVinci Resolve, and other NLEs.
No sync drift, no missing audio, no "unsupported codec".

## Goals
- One page: link or upload → pick MP4 / MOV / MP3 / WAV → download.
- Output always editor-safe (rules below), validated before handing it over.
- Fast when the source is already compatible (stream copy, no re-encode).

## Non-goals (later, maybe)
Accounts, database, playlists, editing/trimming, public hosting, job history.

## Anti-goals
- A file that "downloads" but then drifts out of sync or loses audio in Premiere.
- A complicated UI.

## Constraints
- Runs locally (your PC / a company machine). Windows first.
- Python 3.13, FastAPI, plain HTML/CSS/JS. External tools: FFmpeg, FFprobe, yt-dlp.
- Legal: yt-dlp downloads from YouTube etc. Downloading may break a site's Terms or
  copyright; users are responsible for using media they have rights to. UI shows a one-line notice.

## Approaches
1. **FastAPI + vanilla frontend + FFmpeg/yt-dlp (chosen)** — one process, simplest, handles big files.
2. Next.js + Python API — two apps, no better output. Rejected.
3. Desktop app (Electron/Tauri) — not a web app. Rejected.

## Pipeline
1. **Acquire** — URL: yt-dlp, best video + best audio, merged. Upload: saved to temp dir.
2. **Inspect** — ffprobe JSON: video codec, pix_fmt, r_frame_rate vs avg_frame_rate (VFR check),
   audio codec, sample rate, has-audio.
3. **Decide** — copy streams if already compliant, otherwise transcode.
4. **Convert** — FFmpeg with the preset below.
5. **Validate** — ffprobe the output: expected streams present, duration within 0.5 s of source, CFR.
6. **Report + download** — list of what was detected/fixed, download button.

## Output presets (editor-safe)
| Format | Video | Audio | Notes |
|---|---|---|---|
| MP4 | H.264 High, yuv420p, CRF 18, **constant frame rate** (source rate snapped to standard: 23.976/24/25/29.97/30/50/59.94/60) | AAC 320k, 48 kHz stereo | `+faststart`; stream copy if source is already H.264 + AAC 48k + CFR |
| MOV | ProRes 422 (prores_ks), yuv422p10le, CFR | PCM 24-bit, 48 kHz | best for heavy editing, big files |
| MP3 | — | LAME 320k, 48 kHz | |
| WAV | — | PCM 24-bit, 48 kHz | |

Missing audio in source → MP4/MOV still produced (video only) and reported; MP3/WAV → clear error.

## Backend
- `POST /api/jobs` (url or file + format) → job id
- `GET /api/jobs/{id}` → status, progress %, stage, report
- `GET /api/jobs/{id}/download` → file
- Jobs in memory, 2 run at once (thread pool). Temp files deleted after 1 hour.
- Progress parsed from yt-dlp / FFmpeg output.

## Frontend
Single dark page, Inter typeface. Link field + drag-and-drop zone, four format chips
(MP4 selected by default, short hint under each), Convert button, progress bar with stage
("Downloading → Inspecting → Converting → Validating"), result card with report and Download.

## Setup
`winget install Gyan.FFmpeg`, `pip install -r requirements.txt`, `python app.py` → http://localhost:8000

## Left to the builder
File layout, exact progress parsing, styling details.
