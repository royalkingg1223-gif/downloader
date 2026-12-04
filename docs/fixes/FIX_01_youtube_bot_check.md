# Fix 01: YouTube "Sign in to confirm you're not a bot"

> Paste everything below the line into Antigravity (Agent mode, planning on, highest reasoning).
> Work on branch `build/v1`. Follow `AGENTS.md`.

---

## Bug
Pasting `https://youtu.be/h84cDe80nTA` in the UI shows:
"YouTube asked to sign in to confirm you're not a bot. Try another link or upload the file directly."

## Root cause (already investigated: do NOT re-guess, read this)
Reproduced with `python -m yt_dlp -v --simulate --js-runtimes node <url>` (yt-dlp 2026.11.23, yt-dlp-ejs 0.8.0):

```
[debug] JS runtimes: node-24.19.0                         <- JS runtime OK
[debug] [youtube] [jsc] JS Challenge Providers: ... node  <- EJS solver OK
WARNING: Unable to download webpage: HTTP Error 429: Too Many Requests
tv_samsung player response playability status: LOGIN_REQUIRED
visionos  player response playability status: LOGIN_REQUIRED
ERROR: Sign in to confirm you're not a bot. Use --cookies-from-browser or --cookies
```

The same happens for an unrelated video (`jNQXAC9IVRw`). So:
- **This is not a code bug in the pipeline.** All 50 tests pass. Node and EJS work.
- **YouTube has rate-limited this network's IP** (HTTP 429), probably after many test
  downloads in a row. Once flagged, YouTube demands a signed-in session for every video.
  The flag usually clears after some hours, but it will come back with heavy use, and it is
  almost permanent on cloud/VPS IPs.
- The app has **no way to send YouTube cookies**, so it cannot recover. The error message also
  lumps 429 and bot-check together and gives the user nothing they can act on.

## Approach (do exactly this, keep it small)

### 1. Cookie support (the real fix)
Add two optional settings in `app/config.py`:
- `YTDLP_COOKIES_FILE`: path to a Netscape-format `cookies.txt`. **Preferred.**
- `YTDLP_COOKIES_BROWSER`: e.g. `firefox`, `chrome`, `edge`, `brave`, optionally `chrome:Profile 1`.

In `app/acquire.py`, move option building into a **pure function**
`build_ydl_opts(settings, job_dir, progress_hook) -> dict` and add:
- if cookies file is set and exists → `opts["cookiefile"] = str(path)`
- elif browser is set → `opts["cookiesfrombrowser"] = (browser, profile_or_None, None, None)`
- if the cookies file is set but missing → log a warning at startup; `/api/health` reports it.

Note for the README (Windows reality):
- Chrome/Edge/Brave on Windows encrypt cookies with app-bound encryption and lock the cookie
  database while the browser is open, so `cookiesfrombrowser` often fails there. Firefox works.
- Most reliable: export `cookies.txt` as the yt-dlp wiki describes
  (https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies): open a
  private window, log in to YouTube, export cookies for youtube.com with a "Get cookies.txt LOCALLY"
  type extension, **close the private window** (so the cookies don't rotate), save the file as
  `secrets/youtube_cookies.txt`.
- Use a **secondary Google account**, not a personal or work one. Heavy downloading can get the account flagged.

### 2. Clear error messages
In `friendly_ytdlp_error`, check in this order:
1. `"http error 429"` or `"too many requests"` →
   "YouTube is rate-limiting this network. Wait a few hours, or add YouTube cookies (see README → YouTube cookies)."
2. `"sign in to confirm"` / `"not a bot"` →
   if cookies configured: "YouTube rejected the saved cookies. Export fresh cookies (see README)."
   else: "YouTube needs a signed-in session for this network. Add YouTube cookies (see README → YouTube cookies), or upload the file directly."

Because the 429 shows up as a WARNING and the final error says "sign in", **capture yt-dlp
warnings** in `_YtdlpLogger` (keep a list on the instance). If any warning contains 429, use message 1.

### 3. Logging
- `_YtdlpLogger.warning` and `.error` → `logger.warning(...)` (currently warnings go to debug and are lost).
- Never log cookie values or the cookie file contents.

### 4. Health + UI
- `/api/health` adds `"youtube_cookies": "file" | "browser" | "none" | "missing_file"`.
- UI: under the URL field, show a small muted line only when it's `none`:
  "YouTube may need cookies on some networks. Setup guide in README."
  For `missing_file`, show a warning banner with the path.

### 5. Small bug while you're here
`config.py` reads the **`NODE_PATH`** env var as the node binary. `NODE_PATH` is Node.js's own
module-search-path variable and is often set to a folder. Rename it to **`YTDLP_NODE_PATH`**
(same for `DENO_PATH` → `YTDLP_DENO_PATH`).

### 6. Repo hygiene
- Add `secrets/` and `cookies*.txt` to `.gitignore`. Document the `secrets/` folder in the README; don't commit it.
- README: new section "YouTube cookies" (steps above), plus "Keep yt-dlp updated:
  `pip install -U "yt-dlp[default]"`" (YouTube changes often; an old yt-dlp is the #2 cause of failures).

## Tests (write these first, see them fail, then fix)
In `tests/test_acquire.py` (no network):
1. `friendly_ytdlp_error` with "HTTP Error 429: Too Many Requests" → rate-limit message.
2. bot-check message without cookies → message mentions "Add YouTube cookies".
3. bot-check message with cookies configured → "rejected the saved cookies".
4. `build_ydl_opts` with `YTDLP_COOKIES_FILE` pointing to a temp file → `cookiefile` set, no `cookiesfrombrowser`.
5. `build_ydl_opts` with `YTDLP_COOKIES_BROWSER="chrome:Profile 1"` → `("chrome", "Profile 1", None, None)`.
6. Neither set → no cookie keys.
7. Logger that saw a 429 warning + final "sign in" error → rate-limit message.
8. `YTDLP_NODE_PATH` is used and `NODE_PATH` is ignored.

Add one **live** test marked `@pytest.mark.live` (skipped by default, run with `pytest -m live`):
simulate-extract `https://www.youtube.com/watch?v=jNQXAC9IVRw` using current settings and assert a title is returned.
Register the marker in `pyproject.toml` or `pytest.ini`, with `addopts = -m "not live"`.

## Do NOT
- Don't add proxies, PO-token plugins, browser automation, or retry loops that hammer YouTube.
  Retrying after a 429 makes the block worse.
- Don't change the conversion pipeline. It works.
- Don't commit any cookie file.

## Definition of done
- [ ] `pytest -q` green (all old 50 tests + the new ones)
- [ ] Without cookies, the error is the new actionable message (rate-limit or cookies)
- [ ] With `YTDLP_COOKIES_FILE=secrets/youtube_cookies.txt` set:
      `pytest -m live` passes, and in the UI `https://youtu.be/h84cDe80nTA` → MP4 downloads,
      the report shows fixes, and the file imports into Premiere Pro
- [ ] `/api/health` shows `youtube_cookies`
- [ ] README has the "YouTube cookies" section
- [ ] Commit: `fix(acquire): YouTube cookie support and clear rate-limit errors`
