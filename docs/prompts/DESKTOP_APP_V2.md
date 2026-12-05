# Build Prompt: Media Converter Desktop v2.0 (macOS + Windows), by Scale One Lab

> Paste everything below the line into the agent (GPT Astra, highest reasoning, agent mode).
> The `$skill` names refer to skills in this repo under `.agents/skills/`. If your agent doesn't
> list them, copy that folder to `~/.codex/skills/` (or your agent's skills folder) and restart it.

---

$senior-workflow $editor-safe-media $desktop-packaging $scale-one-ui $release-engineering

Load the five skills above **before anything else** and follow them for the whole task:

| Skill | Use it for |
|---|---|
| `$senior-workflow` | Planning, tests first, small commits, evidence before "done" (whole task) |
| `$editor-safe-media` | Any change near FFmpeg/yt-dlp. The conversion engine must not regress |
| `$desktop-packaging` | pywebview shell, PyInstaller, bundled binaries, data dirs, server hardening |
| `$scale-one-ui` | All UI, branding, icons, About/Settings |
| `$release-engineering` | Versioning, CI on 3 runners, installers, signing, notarization, licenses |

You are a senior engineer at **Scale One Lab**. Turn the existing web app in this repo into
**native desktop apps for macOS (Apple Silicon + Intel) and Windows 10/11**, version **2.0.0**,
branded **"Media Converter, by Scale One Lab"**. Read `AGENTS.md` and `README.md` first.

## 1. What exists (don't rebuild it)
- FastAPI backend in `app/`: yt-dlp download, ffprobe inspection, per-stream copy/encode plan,
  GPU encoder detection, ffmpeg conversion with progress/cancel, 8-check validation. 80 passing tests.
- Single-page UI in `static/` (plain HTML/CSS/JS): link/upload, MP4/MOV/MP3/WAV, quality picker,
  speed/ETA, cancel, report.
- Measured: a 1-min YouTube 8K video → 1080p MP4 in 9.4 s; a 1-hour 1080p file in 1 min 54 s.

**The desktop app wraps this. It does not rewrite it.** The web version (`python run.py`) must keep
working exactly as today.

## 2. What to build

### 2.1 Desktop shell: `desktop/`
- `desktop/main.py`: entry point. Starts uvicorn on `127.0.0.1:<random free port>` in a thread, waits
  for `/api/health`, then opens a **pywebview** window (title "Media Converter", min 560×720,
  remembers size/position). Exactly as in `$desktop-packaging`: single instance, token + Host check,
  clean shutdown that kills ffmpeg children and removes the work dir.
- `desktop/bridge.py`: JS API exposed to the page: `save_output(job_id)` (native Save dialog, default
  `~/Downloads`), `reveal(path)` (Finder/Explorer), `pick_file()` (native Open dialog),
  `app_info()` (version, tool versions, data paths), `open_url(url)` (system browser).
- `--self-test` flag: headless run that converts a generated 2-second clip to MP4, validates it and
  exits 0/1 (used by CI).

### 2.2 Backend changes (minimal, all tested)
- `app/proc.py`: one subprocess helper used by probe/convert/encoders, with `CREATE_NO_WINDOW` on Windows.
- `app/paths.py`: bundled `bin/` resolution and `platformdirs` locations. `config.py` uses it.
  The web mode keeps its current defaults.
- `app/security.py`: middleware that checks the token and Host when `DESKTOP_MODE=1`. Off in web mode.
- yt-dlp self-update (`app/ytdlp_update.py`) as described in `$desktop-packaging`, with tests that mock PyPI.
- `app/__init__.py`: `__version__ = "2.0.0"`. `/api/health` returns it.

### 2.3 UI (`static/`, same files serve web and desktop): follow `$scale-one-ui`
- Header "Media Converter" with "by Scale One Lab"; footer with version and "by Scale One Lab".
- Local fonts (no Google Fonts request; it must work offline).
- Desktop mode (detect `window.pywebview`): Download → Save dialog → "Saved · Show in folder";
  Upload tab "Browse" → native file picker; drag-and-drop still works.
- **Settings** sheet (gear icon, top right): default format and quality, save folder,
  "Ask where to save each time", YouTube cookies file (pick/clear, shows status), yt-dlp version and
  "Update now", active encoder + GPU hint, "Open logs folder".
- **About** dialog: icon, name, version, "by Scale One Lab", tool versions, Licenses.
- **Recent conversions** list under the card (last 10 kept in memory this session, with Reveal and Remove). No database.

### 2.4 Packaging and release: follow `$release-engineering`
- `packaging/app.spec` (PyInstaller onedir), `packaging/binaries.json` + `fetch_binaries.py`
  (pinned FFmpeg/FFprobe/Deno per OS/arch, sha256-verified), `packaging/icon.svg` → `.icns`/`.ico`,
  `packaging/windows/installer.iss`, `packaging/macos/` (entitlements, dmg config).
- `.github/workflows/build.yml`: 3 runners, tests → build → smoke test → (sign) → artifacts → draft release.
- Local build commands documented in README: `python packaging/build.py` on each OS.

## 3. Constraints
- Keep: Python 3.13, FastAPI, vanilla JS, FFmpeg/yt-dlp. Add only: `pywebview`, `pyinstaller`,
  `platformdirs` (and `pytest-mock` if needed). Justify anything else in the PR.
- No accounts, database, telemetry, ads or auto-launch at login.
- Installed size target < 250 MB; cold start to a usable window < 3 s on an M1 / i5 laptop.
- The 80 existing tests stay green; add tests for every new module.
- Never commit binaries, certificates or cookies.

## 4. Order of work (commit after each step, tests green)
1. Plan (`docs/plans/...`), `$senior-workflow`.
2. `app/proc.py`, `app/paths.py`, version: refactor with no behaviour change.
3. `app/security.py` + tests.
4. `desktop/main.py` + `bridge.py` + `--self-test`: runs from source on your OS.
5. UI: branding, local fonts, desktop save/reveal/pick, Settings, About, Recent. Screenshots.
6. yt-dlp self-update + tests.
7. PyInstaller spec + binaries fetch → working build on your OS → smoke test passes.
8. Installers (Inno Setup / dmg), icons.
9. GitHub Actions for all 3 targets, signing steps gated on secrets.
10. README (Download & install, Build from source), CHANGELOG 2.0.0, license files.

## 5. Definition of done
- [ ] `pytest -q` green (old + new tests)
- [ ] From source: `python -m desktop.main` opens the branded window; link → MP4 1080p → Save → Show in folder works
- [ ] Built app on your OS: launches with no console window, `--self-test` exits 0, converts a YouTube
      link and a phone video (MOV); the file imports in Premiere/Resolve (state if you couldn't test this)
- [ ] Closing the window leaves no ffmpeg/python processes running
- [ ] API rejects requests without the token or with a foreign Host (tests)
- [ ] CI workflow builds all 3 targets (unsigned is fine when secrets are absent; say so)
- [ ] Screenshots: main screen, converting, done, Settings, About, on macOS or Windows
- [ ] PR description: what changed, evidence, what's untested, release checklist, GPL note for human review

## 6. Do NOT
- Don't switch to Electron/Tauri/React or rewrite the backend.
- Don't change conversion behaviour (`$editor-safe-media`) unless a test proves a bug.
- Don't bundle cookies, don't log tokens or cookie values.
- Don't mark anything done without running it.
