# Editor-Ready Media Downloader

A local web application for downloading links (via `yt-dlp`) or converting uploaded media files into **Premiere Pro** and **DaVinci Resolve**-ready formats (**MP4**, **MOV ProRes**, **MP3**, **WAV**) with constant frame rate enforcement, 48 kHz audio alignment, and automated output validation.

## Prerequisites

- **Python 3.13**
- **FFmpeg & FFprobe**
  - Windows:
    ```powershell
    winget install Gyan.FFmpeg
    ```
  - macOS: `brew install ffmpeg`
  - Linux (Debian/Ubuntu): `sudo apt install ffmpeg`
- **Node.js** (or Deno) — required by `yt-dlp` EJS challenge solving on YouTube links

## Setup

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```powershell
python run.py
```

Open `http://127.0.0.1:8000`.

### Environment Variables

| Variable | Default | Description |
|---|---|---|
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `8000` | Listen port |
| `WORK_DIR` | `./work` | Temporary job folder root |
| `MAX_UPLOAD_MB` | `4096` | Maximum upload file size in MB |
| `JOB_TTL_MIN` | `60` | Minutes before job folders expire |
| `FFMPEG_PATH` | auto | Custom path to `ffmpeg` binary |
| `FFPROBE_PATH` | auto | Custom path to `ffprobe` binary |
| `NODE_PATH` | auto | Custom path to `node` binary for `yt-dlp` |

## Test

```powershell
pytest -q
```

Tests generate synthetic clips with `ffmpeg` (`lavfi`), verify probe/preset/convert/validate logic, and test the FastAPI endpoints.

## Docker

```bash
docker build -t editor-media-downloader .
docker run --rm -p 8000:8000 editor-media-downloader
```

The container listens on `0.0.0.0:8000` with Python 3.13, FFmpeg, and Node.js installed.

## Legal Notice

Only download media you own or have permission to use. Downloading content from third-party platforms may be subject to copyright law and platform Terms of Service; you are solely responsible for ensuring you have the right to use any media processed with this tool.
