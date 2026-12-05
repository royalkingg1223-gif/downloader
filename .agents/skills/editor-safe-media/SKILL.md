---
name: editor-safe-media
description: Rules for producing media that imports cleanly into Premiere Pro and DaVinci Resolve. Use before touching app/presets.py, probe.py, convert.py, validate.py, acquire.py or encoders.py, or anything that changes what FFmpeg/yt-dlp produce.
---

# Editor-safe media (do not regress this)

Promise: **the file imports into Premiere/Resolve with no drift, no missing audio, no unsupported
codec and no laggy timeline, as fast as possible.** Every rule below has a test. Read
`app/presets.py` before changing anything.

## Output contract
| Format | Video | Audio |
|---|---|---|
| MP4 | H.264 High, yuv420p, constant frame rate, even dimensions, Rec.709 SDR | AAC 48 kHz stereo |
| MOV | ProRes 422 (prores_ks profile 2, yuv422p10le), CFR | PCM 24-bit 48 kHz |
| MP3 | – | 320 kbps, 48 kHz |
| WAV | – | PCM 24-bit, 48 kHz |

## Speed rules (why v2 is 10–50× faster than v1)
1. **Download the right stream.** yt-dlp `format_sort`: `res:<cap>` (short side), `fps`,
   `vcodec:h264`, `acodec:aac`. MP3/WAV download audio only (`ba/b`). Avoid HDR (`dynamic_range=SDR`).
2. **Decide video and audio separately.** Copy the video if it's H.264 yuv420p, CFR, even, SDR, not rotated
   and within the cap. If only the audio is wrong, re-encode only the audio.
3. **Re-encode only when forced**, using the GPU encoder that passed a real 5-frame probe
   (`app/encoders.py`), else x264 `faster` CRF 18. GPU H.264 stops at 4096 px, so fall back to x264 above that.
4. 1-second GOP on encodes, for smooth scrubbing.

## Never
- Re-encode a stream that passes the copy test.
- Default links to "best" resolution (8K AV1 means minutes of CPU time and a laggy timeline).
- Tag BT.709 on a stream you didn't tone-map.
- Let a file that fails any of the 8 `validate.py` checks be downloaded.
- Use `shell=True` or string-built commands.

## Windows desktop
Every subprocess (ffmpeg, ffprobe, encoder probes) must use
`creationflags=subprocess.CREATE_NO_WINDOW` on Windows, or a console flashes for each call. Put this in
ONE helper module (`app/proc.py`) and use it everywhere.

## Before saying it works
`pytest -q` is green, and if you changed a preset, convert a real file and ffprobe the result yourself.
