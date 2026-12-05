---
name: release-engineering
description: Versioning, CI builds, installers, code signing, notarization and release checklist for the Scale One Lab desktop apps. Use for .github/workflows, packaging/, version bumps, CHANGELOG and releases.
---

# Release engineering

## Versioning
- One source of truth: `app/__init__.py` → `__version__ = "X.Y.Z"` (SemVer). The UI footer, About
  dialog, installer metadata and Info.plist all read it. Never hardcode a version anywhere else.
- `CHANGELOG.md` (Keep a Changelog format). Every release has an entry.

## CI (GitHub Actions): PyInstaller can't cross-compile, so build on each OS
`.github/workflows/build.yml`, triggered on tags `v*` and manually:
| Runner | Output |
|---|---|
| `windows-latest` | `MediaConverter-<ver>-win-x64-setup.exe` (Inno Setup) + portable `.zip` |
| `macos-14` (Apple Silicon) | `MediaConverter-<ver>-mac-arm64.dmg` |
| `macos-13` (Intel) | `MediaConverter-<ver>-mac-x64.dmg` |
Each job runs: install deps → `pytest -q` → fetch binaries → PyInstaller → installer → **smoke test**
(launch the built app headless with `--self-test`, which starts the server, runs `/api/health`, converts a
2-second synthetic clip to MP4, and exits 0) → upload artifact. A failed smoke test fails the release.
Tagged builds publish a draft GitHub Release with SHA256SUMS.txt.

## Signing (secrets come from repo secrets, never from files)
- **macOS**: Developer ID Application cert + hardened runtime + entitlements (no JIT needed) → sign the
  bundled binaries first, then the app → `notarytool submit --wait` → `stapler staple`. Without this,
  Gatekeeper blocks the app. Secrets: `MACOS_CERT_P12`, `MACOS_CERT_PASSWORD`, `APPLE_ID`, `APPLE_TEAM_ID`,
  `APPLE_APP_PASSWORD`.
- **Windows**: Authenticode-sign the exe and the installer (`signtool`, SHA-256, timestamped). Unsigned
  builds trigger SmartScreen warnings. Secrets: `WIN_CERT_PFX`, `WIN_CERT_PASSWORD`.
- If the secrets are missing, the workflow still builds **unsigned** artifacts and says so in the summary. It never fails silently.

## Installers
- Windows (Inno Setup): per-user install (no admin), Start Menu + optional desktop shortcut,
  publisher "Scale One Lab", uninstaller removes the app, not the user data (ask).
- macOS: `.dmg` with the app and an Applications shortcut, background image with "by Scale One Lab".

## Licenses (ship them)
`LICENSES/` in the bundle and an About → Licenses view: FFmpeg (GPL build: include license text and the
exact source URL of the build), yt-dlp (Unlicense), Deno (MIT), pywebview (BSD), FastAPI/Starlette (MIT).
Flag GPL distribution for human review in the PR. Do not decide it yourself.

## Release checklist (put it in the PR description)
- [ ] Version bumped, CHANGELOG entry
- [ ] CI green on all 3 runners, smoke tests passed
- [ ] Manually: install → convert a YouTube link (MP4 1080p) and a phone video (MOV) → import into Premiere
- [ ] Uninstall leaves no running processes
