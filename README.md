# Media Converter, by Scale One Lab

Paste a link or drop a file, pick **MP4, MOV, MP3 or WAV**, and get a file that imports
straight into **Premiere Pro** and **DaVinci Resolve**: no audio drift, no missing audio,
no "unsupported codec", no laggy 8K timelines.

It runs as a standalone desktop app on Windows and macOS (or locally in your browser from source). It's built on existing tools, **yt-dlp** (downloading),
**FFmpeg** (converting) and **FFprobe** (inspecting), with a small FastAPI server and a
one-page UI.

---

## Download and install

| Computer | Download |
| --- | --- |
| Mac with Apple Silicon | [Download for Apple Silicon (.dmg)](https://github.com/royalkingg1223-gif/downloader/releases/download/v2.0.1/MediaConverter-2.0.1-mac-arm64.dmg) |
| Mac with an Intel processor | [Download for Intel (.dmg)](https://github.com/royalkingg1223-gif/downloader/releases/download/v2.0.1/MediaConverter-2.0.1-mac-x64.dmg) |
| Windows 10 or 11, 64-bit | [Download the Windows installer (.exe)](https://github.com/royalkingg1223-gif/downloader/releases/download/v2.0.1/MediaConverter-2.0.1-win-x64-setup.exe) |

### Install on Windows

Run the setup installer to install Media Converter per user without Python, FFmpeg, or administrator rights, then launch it from the Start Menu.

For the portable version, extract the entire [Windows ZIP](https://github.com/royalkingg1223-gif/downloader/releases/download/v2.0.1/MediaConverter-2.0.1-win-x64.zip) before running `MediaConverter.exe`.

> **Note:** Because the Windows installer is currently unsigned, Windows SmartScreen may show a *"Windows protected your PC"* prompt—click **More info** → **Run anyway** if you trust this release.

### Install on macOS

Open the **Apple menu** → **About This Mac** to choose your download. If you see **Chip**, choose Apple Silicon. If you see **Processor** followed by Intel, choose Intel. [Apple’s guide to identifying your Mac](https://support.apple.com/en-us/116943)

Open the downloaded `.dmg`, drag **Media Converter** to **Applications**, then open it from there. The app includes FFmpeg and runs without a separate Python installation.

> The macOS installers for this release are unsigned. If Gatekeeper displays an alert, see [Apple’s guide to opening downloaded apps](https://support.apple.com/en-us/102445).

[Release notes and all downloads](https://github.com/royalkingg1223-gif/downloader/releases/tag/v2.0.1) · [SHA-256 checksums](https://github.com/royalkingg1223-gif/downloader/releases/download/v2.0.1/SHA256SUMS.txt)

![Media Converter main screen](docs/screenshots/windows-main.png)

The desktop file picker reads the selected media in place. Keep the file and its drive available until conversion finishes.

In the desktop window, **Save** writes the validated output to your chosen location. **Show in folder** reveals it in Explorer or Finder. Settings contains format and quality defaults, the destination folder, YouTube cookie selection and the downloader update control. Updates take effect on restart. Recent conversions last for the current session. Settings, cookies and logs use per-user OS directories.

### Build from source

Use Python 3.13 in an activated virtual environment on the target OS.

```sh
python -m pip install -r requirements-desktop.txt
python -m desktop.main
python -m desktop.main --self-test
python packaging/build.py
```

The pinned Windows desktop FFmpeg build specifies NVIDIA driver 522.25 or newer for NVENC. The runtime tests an actual encode before enabling GPU acceleration. The source launcher uses system FFmpeg and FFprobe. The build command fetches architecture-specific FFmpeg, FFprobe and Deno, verifies their pinned SHA-256 digests and builds the windowed app under `dist/`. On Windows run `dist/MediaConverter/MediaConverter.exe --self-test`. On macOS run `"dist/Media Converter.app/Contents/MacOS/MediaConverter" --self-test`. The smoke test generates a two-second clip, submits it through the local API, checks the validated download and returns a process exit code.

Install Inno Setup 6 to compile `packaging/windows/installer.iss`, supplying `/DAppVersion=<version from app/__init__.py>`. On macOS use `bash packaging/macos/package.sh dist/MediaConverter.dmg`. Manual Actions runs produce artifacts. Version tags matching the application version produce a draft release after all three native builds pass. Signing uses the certificate secrets listed in the workflow. Unsigned builds may trigger SmartScreen or Gatekeeper. Web mode starts with `python run.py` as described below.

## Why this exists

Files from typical downloader sites often break in editing software:

| Problem in the editor | Real cause | What this app does |
|---|---|---|
| Audio slowly drifts out of sync | Variable frame rate (phone and screen recordings) | Converts to a **constant frame rate** |
| "File format not supported" / no audio | VP9 / AV1 video, Opus audio | Converts to **H.264 + AAC** or **ProRes + PCM** |
| Audio pops or wrong pitch on export | 44.1 kHz audio in a 48 kHz timeline | Resamples to **48 kHz** |
| Timeline stutters and lags | 8K/4K long-GOP video | **Caps quality (1080p by default)**, 1-second keyframes when re-encoding |
| Washed-out colours | HDR (iPhone HLG, HDR10) | **Tone-maps to Rec.709** |
| Sideways video | Rotation metadata | Applies the rotation |

Every output is checked with FFprobe (8 checks) before you can download it.

## How it's fast

Most tools re-encode everything. This app re-encodes only what it has to:

1. **Download the right stream.** For links it takes the best version at or below your chosen
   quality and prefers H.264 + AAC, the streams editors already accept. For MP3/WAV it
   downloads the **audio only**.
2. **Decide video and audio separately.** If the video is already editor-safe it is **copied
   bit-for-bit** (no quality loss, takes seconds), and only the audio is fixed.
3. **Re-encode only when needed.** It uses your GPU (NVIDIA NVENC, Intel Quick Sync, AMD AMF)
   when one works, or the CPU (x264) otherwise.

Measured on this project's dev laptop (i5-12450HX, RTX 4050):

| Job | Result |
|---|---|
| YouTube "Berlin in 8K" (1 min), MP4 1080p | **9.4 s total**, 34 MB, video copied (before v2: 8K re-encode, 691 MB, minutes) |
| 1-hour 1080p video, 2.8 GB (YouTube-style: H.264 + 44.1 kHz AAC), MP4 upload | **1 min 54 s** to convert, video copied, 8/8 checks |

## Quick start

### Windows

You need **Python 3.13** and **FFmpeg**. Node.js is recommended for YouTube.

```powershell
winget install Gyan.FFmpeg          # FFmpeg + FFprobe (restart the terminal afterwards)
winget install OpenJS.NodeJS.LTS    # lets yt-dlp solve YouTube's JavaScript checks

git clone <your-repo-url> downloader
cd downloader
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

python run.py
```

Open **http://localhost:8000**.

### macOS

Install [Homebrew](https://brew.sh) first if you don't have it, then:

```bash
brew install python@3.13 ffmpeg node

git clone <your-repo-url> downloader
cd downloader
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python run.py
```

Open **http://localhost:8000**. On Apple Silicon (M1–M4), re-encoding uses the built-in
**VideoToolbox** hardware encoder automatically.

### Linux (Debian/Ubuntu)

```bash
sudo apt install python3 python3-venv ffmpeg nodejs
```

Then follow the same steps as macOS.

## Using it

1. **Link** tab: paste a YouTube (or other site) link. **Upload** tab: drop a file.
2. Pick a **format**:

   | Format | What you get | Use it when |
   |---|---|---|
   | **MP4** | H.264 + AAC 48 kHz, constant frame rate | Default. Works everywhere. |
   | **MOV** | ProRes 422 + 24-bit PCM | Heavy editing or colour work. Large: ~60 GB/hour at 1080p. Won't play in Windows Media Player/Photos (no ProRes decoder); use Premiere, Resolve, VLC or QuickTime. |
   | **MP3** | 320 kbps, 48 kHz | Music or voice-over |
   | **WAV** | 24-bit PCM, 48 kHz | Audio editing, best quality |

3. Pick a **quality** (video formats only). **1080p** is the default for links: it is usually
   copied without re-encoding and edits smoothly on any machine. 1440p and 4K are re-encoded
   (YouTube only serves VP9/AV1 at those sizes), so they take longer. Uploads default to
   **Original**.
4. Click **Convert**. You'll see the stage, speed and time left, and you can **Cancel** at any time.
5. **Download.** The report lists what was fixed, whether the video was copied or re-encoded,
   how long it took, and the 8 checks.

## Long videos (1 hour+)

- With the default 1080p MP4, a YouTube download is usually **copied**: conversion takes
  well under a minute, and the download speed is what limits the total time.
- Re-encoding (1440p/4K, VP9/AV1 uploads, phone videos) runs at roughly real time or better
  on the CPU, and much faster on a working GPU encoder.
- The app checks **free disk space** before converting and deletes the source file once the
  output passes its checks. Finished files are deleted after `JOB_TTL_MIN` (60 min by default).
- Uploads up to `MAX_UPLOAD_MB` (4 GB by default) are streamed to disk, never held in memory.

## Faster re-encoding with your GPU

At startup the app tries a tiny real encode with VideoToolbox (Mac), NVENC, Quick Sync and AMF, then uses the
first one that works. If none works it uses the CPU, and the page shows a banner
explaining why. A common reason:

> *Your NVIDIA driver is too old for this FFmpeg.* Update to driver **610 or newer**
> (GeForce Experience / NVIDIA App, or nvidia.com/drivers) and restart the app.

To force an encoder, set `VIDEO_ENCODER=libx264` (or `h264_videotoolbox`, `h264_nvenc`, `h264_qsv`, `h264_amf`).

## YouTube cookies

YouTube sometimes blocks a network after many downloads (HTTP 429 *Too Many Requests*, or
*"Sign in to confirm you're not a bot"*). Every downloader hits this; it is a YouTube limit,
not a bug. Waiting a few hours usually clears it. To avoid it, give yt-dlp a signed-in
session:

1. Use a **secondary Google account**, not your personal or work one.
2. Open a **private/incognito window**, sign in to YouTube, and export the cookies for
   `youtube.com` with a *"Get cookies.txt LOCALLY"*-style browser extension.
3. **Close the private window** right away, so YouTube doesn't rotate the cookies.
4. Save the file as `secrets/youtube_cookies.txt` in this folder. It is picked up
   automatically; `secrets/` is git-ignored.

Alternatives: `YTDLP_COOKIES_FILE=<path>` or `YTDLP_COOKIES_BROWSER=firefox`. On Windows,
Chrome, Edge and Brave lock and encrypt their cookies, so reading them directly often fails;
use the file.

For safety, cookies are **only sent to YouTube addresses**, never to other sites you paste.
See the [yt-dlp cookie guide](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies).

**Keep yt-dlp updated.** YouTube changes often, and an old yt-dlp is the most common cause of failures:

```powershell
pip install -U "yt-dlp[default]"
```

## Configuration

Set these as environment variables (all optional):

| Variable | Default | What it does |
|---|---|---|
| `HOST` | `127.0.0.1` | Bind address. Use `0.0.0.0` to share on your network. |
| `PORT` | `8000` | Port |
| `WORK_DIR` | `./work` | Temporary job files |
| `MAX_UPLOAD_MB` | `4096` | Upload size limit |
| `JOB_TTL_MIN` | `60` | Minutes before finished files are deleted |
| `MAX_WORKERS` | `2` | Jobs processed at the same time |
| `VIDEO_ENCODER` | `auto` | `auto`, `libx264`, `h264_videotoolbox`, `h264_nvenc`, `h264_qsv`, `h264_amf` |
| `YTDLP_COOKIES_FILE` | `secrets/youtube_cookies.txt` if present | Netscape cookies file for YouTube |
| `YTDLP_COOKIES_BROWSER` | – | e.g. `firefox` or `chrome:Profile 1` |
| `FFMPEG_PATH` / `FFPROBE_PATH` | auto | Custom FFmpeg / FFprobe binaries |
| `YTDLP_NODE_PATH` / `YTDLP_DENO_PATH` | auto | JavaScript runtime for YouTube |

## API

| Method | Path | |
|---|---|---|
| `GET` | `/api/health` | Tool versions, active encoder, GPU hint, cookie status |
| `POST` | `/api/jobs` | Form fields `format` (mp4/mov/mp3/wav), optional `quality` (720/1080/1440/2160/source), plus `url` **or** `file` → `{id}` |
| `GET` | `/api/jobs/{id}` | Status, stage, progress, speed, ETA, report |
| `POST` | `/api/jobs/{id}/cancel` | Cancel a running job |
| `GET` | `/api/jobs/{id}/download` | The finished file |

## How it works

```
 link ──► yt-dlp ──────┐                      ┌──► copy video  ─┐
 (best stream ≤ quality,│                      │                 │
  prefers H.264/AAC)    ├─► FFprobe ─► plan ───┤                 ├─► FFmpeg ─► FFprobe ─► download
 upload ───────────────┘   (inspect)  (per     ├──► encode video ─┤   (convert)  (8 checks)
                                       stream) └──► fix audio ────┘
```

| File | Role |
|---|---|
| `app/acquire.py` | yt-dlp download (stream selection, cookies, errors) and upload saving |
| `app/probe.py` | FFprobe → `MediaInfo` (codecs, frame rate/VFR, HDR, rotation) |
| `app/presets.py` | **The decisions**: copy vs encode per stream, quality cap, FFmpeg arguments |
| `app/encoders.py` | GPU/CPU H.264 encoder detection |
| `app/convert.py` | Runs FFmpeg with progress, speed and cancel |
| `app/validate.py` | 8 output checks (streams, codecs, 48 kHz, CFR, duration, A/V offset, resolution) |
| `app/jobs.py` | Job queue, progress/ETA, disk check, cleanup |
| `app/main.py` | FastAPI routes |
| `static/` | The single-page UI (plain HTML/CSS/JS) |

## Tests

```powershell
pytest -q
```

About 80 tests. They generate synthetic clips with FFmpeg (VP9/Opus, variable frame rate, odd
sizes, HDR HLG, 44.1 kHz audio, audio-only, 60-second files) and run the real pipeline
end to end, including cancelling a running job. No network is needed.

## Docker / hosting later

```bash
docker build -t editor-media-downloader .
docker run --rm -p 8000:8000 -v ./secrets:/app/secrets editor-media-downloader
```

Before putting it online:
- Add a password (or put it behind your company VPN).
- YouTube blocks most cloud/VPS addresses, so you'll need cookies.
- Re-encoding needs CPU or a GPU instance. Serverless platforms (Vercel, Netlify) don't fit:
  they limit request size and run time.

## Legal

Only download media you own or have permission to use. Downloading from third-party
platforms may be restricted by copyright law and the platform's Terms of Service. You are
responsible for how you use this tool.
