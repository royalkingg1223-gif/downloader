---
name: desktop-packaging
description: How this repo becomes native macOS and Windows apps (pywebview + PyInstaller, bundled FFmpeg/Deno, user data dirs, local-server hardening). Use for anything under desktop/, packaging/, build scripts, or code that behaves differently when frozen.
---

# Desktop packaging (macOS + Windows)

## Architecture (decided, don't swap it)
- **One Python process**: a uvicorn server on `127.0.0.1:<free random port>` in a background thread,
  plus a **pywebview** native window (WebView2 on Windows, WKWebView on macOS) showing it.
  Same FastAPI backend and same `static/` UI as the web version. No Electron, no Node runtime in the app.
- **PyInstaller** `--onedir` (fast start, no temp extraction). One spec file: `packaging/app.spec`.
- Rejected: Electron (+150 MB, second runtime), Tauri (Rust toolchain plus a Python sidecar: two
  build systems), one-file PyInstaller (slow start, antivirus false positives).

## Bundled tools (GUI apps don't see the user's PATH, especially /opt/homebrew on macOS)
`bin/` inside the bundle: `ffmpeg`, `ffprobe`, `deno` (yt-dlp's JavaScript runtime for YouTube).
- Resolve in this order: env var → bundled `bin/` (`sys._MEIPASS` / next to the executable) → PATH.
- Fetch them with `packaging/fetch_binaries.py` from a pinned manifest
  `packaging/binaries.json` (url + sha256 per OS/arch). Verify the hash and fail the build on a mismatch.
- macOS: `chmod +x`, and they must be **codesigned with the app** (hardened runtime) or notarization fails.
- FFmpeg NVENC needs a recent NVIDIA driver; the app already detects this and falls back. Document the
  minimum driver of the FFmpeg build you pin.

## Writable locations (the app bundle is read-only)
Use `platformdirs`: `user_data_dir("Media Converter", "Scale One Lab")` for `secrets/` (cookies)
and settings, `user_cache_dir` for `work/`, `user_log_dir` for rotating logs.
Finished files are saved to the user's choice (Save dialog), defaulting to `~/Downloads`.

## yt-dlp must stay updatable (YouTube breaks old versions within weeks)
- On launch (at most once a day, in the background), check PyPI for newer `yt-dlp` and `yt-dlp-ejs`.
  Download the **pure-Python wheels** to `user_data_dir/pylib/`, verify the sha256 from PyPI, and on the
  next start put that folder at the front of `sys.path` **before** `import yt_dlp`. The bundled copy is the fallback.
- Show the active yt-dlp version in Settings, with an "Update now" button.

## Local-server hardening (another website must never drive the app)
- Random port; reject any request whose `Host` isn't `127.0.0.1:<port>`.
- Per-launch random token, injected into the page by the desktop shell. All `/api/*` calls must send it
  in a header; reject everything else with 403. No CORS.
- Bind to 127.0.0.1 only in desktop mode, never 0.0.0.0.

## Lifecycle
- Single instance (lock file in the data dir); a second launch focuses the existing window.
- On window close: cancel jobs, **kill child ffmpeg processes**, delete the work dir, stop uvicorn.
- Windows: `CREATE_NO_WINDOW` on every subprocess (see `$editor-safe-media`).
- If the WebView2 runtime is missing on Windows 10, show a clear message with the download link.

## Downloads inside a webview
`<a download>` is unreliable in webviews. In desktop mode, the Download button calls the JS bridge
`window.pywebview.api.save_output(job_id)`, which opens a native Save dialog and copies the file there.
After saving, offer **Show in Finder/Explorer**. Browser mode keeps the normal link.
