# AGENTS.md — rules for every coding agent in this repo

Applies to Antigravity, Claude Code, Codex, Cursor or any other agent.

## Project
Editor-Ready Media Downloader: a local web app. Paste a link or upload a file, pick
MP4 / MOV / MP3 / WAV, and download a file that imports cleanly into Premiere Pro and DaVinci Resolve.

## Source of truth (read before coding)
1. `docs/ANTIGRAVITY_PROMPT.md`: full build spec (API, ffmpeg presets, UI, tests, definition of done)
2. `docs/superpowers/specs/2026-12-05-media-downloader-design.md`: design and reasoning

## Skills (in `.agents/skills/`, load the ones that match your task)
- `$senior-workflow`: every task (plan, tests first, evidence before "done")
- `$editor-safe-media`: anything touching FFmpeg / yt-dlp / presets / validation
- `$desktop-packaging`: desktop app, PyInstaller, bundled binaries, local-server hardening
- `$scale-one-ui`: any UI change, branding ("by Scale One Lab")
- `$release-engineering`: versions, CI, installers, signing, releases

Current build prompt: `docs/prompts/DESKTOP_APP_V2.md`.

## Stack (do not change without asking)
Python 3.13 · FastAPI · Uvicorn · vanilla HTML/CSS/JS · FFmpeg/FFprobe · yt-dlp (Python library) · pytest

## Rules
- Keep it simple. No database, accounts, playlists, editing, or extra libraries.
- Use `subprocess` with argument lists only, never `shell=True`.
- The output must pass `validate.py` checks before the user can download it.
- Run `pytest` before saying something works. Report failures honestly.
- Work on a branch (`build/v1` or `feat/<name>`), not directly on `main`. Commit in small, clear steps.
- Never commit media files, `.venv/`, `work/`, or secrets.
- If something in the spec is unclear, stop and ask instead of guessing.

## Commands
```
python -m venv .venv && .venv\Scripts\activate     # Windows
pip install -r requirements.txt
python run.py                                      # http://localhost:8000
pytest -q
```
