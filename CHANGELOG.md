# Changelog

## 2.0.1 · 2026-12-07

- The desktop file picker starts conversions directly from the selected file, saving one full-file copy before progress appears.
- Browser uploads save the received file in a single worker, reducing the delay before conversion starts.
- Audio exports, ProRes exports and MP4 jobs that can copy the video can proceed while hardware H.264 detection runs.
- The install guide links directly to the Apple Silicon and Intel Mac installers.

## 2.0.0 · 2026-12-05

### Added

- Native desktop window, file picker, validated output saves and Finder or Explorer reveal.
- Settings for output defaults, destination, cookies and downloader updates. About includes tool versions and third-party licenses.
- Session history for the last ten conversions and locally bundled fonts.
- Authenticated desktop API, per-user storage, rotating logs and a headless conversion self-test.
- Build definitions for Windows x64 and Apple Silicon and Intel Macs, with signing and draft release steps.
