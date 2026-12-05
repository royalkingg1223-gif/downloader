---
name: scale-one-ui
description: Design system and UI quality bar for the Scale One Lab Media Converter (web + desktop). Use for any change in static/ (HTML, CSS, JS), window chrome, icons, About/Settings screens.
---

# Scale One Lab UI

Feel: a calm, precise professional tool (Linear, Raycast, Vercel settings). One screen, nothing loud.

## Tokens (in `static/styles.css` `:root`; reuse them, never hardcode colours)
bg `#0B0C0E` · surface `#141518` · border `#24262B` · text `#ECEDEE` · muted `#8A8F98` ·
accent `#4F8CFF` · success `#3FB950` · warning `#D29922` · error `#F85149`.
Inter for UI (13–15 px, 600 for headings), JetBrains Mono for technical text. 8 px grid, 12 px card radius.
Desktop app: **bundle the fonts locally** (woff2 in `static/fonts/`), with no Google Fonts request. It must work offline.

## Brand
- Header: product name **"Media Converter"**, with a muted **"by Scale One Lab"** next to it or under it.
- Footer: `v{version} · by Scale One Lab · Only download media you own or have permission to use.`
- App icon: simple geometric mark in the accent blue (rounded square + play triangle), exported as
  `.icns`, `.ico` (16–256 px) and the favicon from ONE source SVG in `packaging/icon.svg`.
- About dialog: name, version, "by Scale One Lab", yt-dlp/FFmpeg versions, Licenses link.

## Rules
- No gradients, glassmorphism, emojis, stock illustrations or animated backgrounds.
- Every state is designed: empty, dragging, uploading, downloading (speed + ETA), converting,
  validating, done, error, cancelled, offline/tool missing.
- Motion: 120–200 ms ease-out for state changes only. Respect `prefers-reduced-motion`.
- Keyboard: everything reachable, visible focus ring, arrow keys in radio groups, Enter submits,
  Esc cancels dialogs. `aria-live` on status. Contrast ≥ 4.5:1.
- Desktop window: min 560×720, remembers size/position; native title bar; dark appearance on macOS.
- Copy: short, plain words, no jargon in the main path ("Video copied without re-encoding", not "remux").
- Check at 375 px and 1440 px wide and in the desktop window, and take screenshots before saying "done".
