# Changelog

## 2.0.4 · 2026-12-10

- **MOV (ProRes) conversions are about 5.7× faster.** They now use FFmpeg's `prores_aw` encoder instead of `prores_ks`. It's the same Apple ProRes 422 (`apcn`, 10-bit 4:2:2) that Premiere Pro and DaVinci Resolve import. At 1080p30 on the same PC it encoded 30 fps against 5 fps.
- The MOV hint states the real speed (about as long as the video plays at 1080p) and points out that MP4 is usually ready in seconds.

## 2.0.3 · 2026-12-10

2.0.1 and 2.0.2 were never published: GitHub didn't assign an Apple Silicon build machine, and the release waited on it. The release now ships Windows and the Mac build (which runs on every Mac). A native Apple Silicon build is attached later when a machine is available. Mac disk-image creation now retries when the build machine reports the image busy.

### Save location

- The main screen shows a **Save to** row with the destination folder and a **Change** button. It used to be hidden behind the Settings gear.
- Finished files are saved to that folder automatically (`~/Downloads` by default), and the done screen says **Saved to …**. **Show in Finder** (Mac) or **Show in File Explorer** (Windows) opens the file's location.
- If the folder can't be written, the job stays on screen and **Save as…** offers another place.
- "Ask where to save each file" is still in Settings, now off by default.

### Download speed

- The done screen shows how long the download took and its speed, separately from conversion time, so a slow network can be told apart from a slow conversion.
- If YouTube's JavaScript check fails (which throttles downloads), the app now says so and logs it.
- `/api/health` reports the JavaScript runtime (Deno) that yt-dlp uses for that check.
- Every finished job logs its format, encoder, timings and download speed to `converter.log`.
- Macs no longer try Windows GPU encoders at startup, and the health check no longer waits for GPU detection.
- The installer self-test fails when the bundled Deno doesn't run and when saving to a folder fails, so a broken Mac build can't be released.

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
