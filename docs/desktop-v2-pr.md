# Media Converter desktop 2.0.0

Wraps the existing converter in a native window with a private loopback API, native file dialogs, session history, offline fonts and per-user settings. The Windows and macOS recipes bundle checksum-verified FFmpeg, FFprobe and Deno. The downloader updater stages verified wheels for activation after restart.

## Windows evidence

| Check | Observed |
|---|---|
| Regression suite with pinned FFmpeg and FFprobe | 89 passed in 29.66 s, two upstream deprecation warnings |
| Two-second MP4 through the packaged API | Self-test exited 0. Eight checks passed, H.264/AAC at 48 kHz, 25 fps CFR, zero reported A/V offset |
| YouTube, Blender Foundation's Big Buck Bunny | 10:35 converted to 1920 × 1080 at 60 fps in 48 s on the final build. Eight checks passed. Native Save wrote 280,134,502 bytes to Downloads |
| Phone recording | Apple iPhone 4 source opened with the native picker. Output was a 133,041,532-byte MOV with ProRes 422, 24-bit PCM at 48 kHz, 1280 × 720 at 24 fps CFR. Saved and invoked Show in folder |
| Close during conversion | Observed a live FFmpeg child. Closing the window returned exit 0 and the observed child exited |
| Installer lifecycle | Per-user install, installed self-test and silent uninstall passed. Approximately 159 MB of file data on disk with Windows executable compression, approximately 335 MB logical size including uninstaller |
| Startup | Instrumented process launch to populated WebView2 window ranged from 2.4 s to 10.2 s. The 3 s target is still open |
| Web UI | Loaded through run.py at 375 px and 1440 px, opened Settings, and checked horizontal overflow |

Phone source supplied by the [FFmpeg sample archive](https://samples.ffmpeg.org/ffmpeg-bugs/trac/ticket2958/from_iphone4.MOV). Photos and recordings from the user's library were unnecessary.

### Windows screenshots

[Main](screenshots/windows-main.png) · [Converting](screenshots/windows-converting.png) · [Done](screenshots/windows-done.png) · [Settings](screenshots/windows-settings.png) · [About](screenshots/windows-about.png)

## Release checklist

- [x] Version, changelog, Windows setup and portable ZIP.
- [x] Local Windows smoke test, native browse, save, reveal and shutdown.
- [ ] Run hosted builds for Windows, Apple Silicon and Intel. Both pinned macOS FFmpeg archives were verified on Windows. macOS launch, signing, notarization and installer layout need native execution.
- [ ] Verify the output imports in Premiere Pro and DaVinci Resolve. Premiere's bridge failed to connect. Resolve was unavailable on the test machine.
- [ ] Measure cold start on reference machines and verify installed footprint on macOS.
- [x] Review redistribution of the Jellyfin GPL FFmpeg build, its linked libraries and corresponding source before publishing. Approved by project owner for v2.0.0; the [pinned build and source](https://github.com/jellyfin/jellyfin-ffmpeg/releases/tag/v8.1.3-2) and license text are included in the bundle.
- [x] Approve shipping unsigned v2.0.0 installers (no signing credentials configured; Windows SmartScreen note documented in README.md).

The Windows artifacts produced locally are unsigned. Manual workflow runs upload artifacts. Matching version tags create a draft release after smoke tests pass on all three runners.
