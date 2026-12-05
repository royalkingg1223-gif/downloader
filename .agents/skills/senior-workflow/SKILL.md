---
name: senior-workflow
description: How to work in this repo like a senior engineer: plan, small verified steps, tests first, evidence before claims, honest reporting. Use at the start of every task and before every "done".
---

# Senior workflow

## Before coding
1. Read `AGENTS.md`, the task prompt, and the code you'll touch. Don't re-ask what the repo answers.
2. Write a short plan in `docs/plans/<date>-<topic>.md`: goal, steps (each small enough to verify),
   risks, what you will NOT do. Then start.
3. Work on a branch (`feat/<topic>`), never on `main`.

## While coding
- **Tests first** for logic: write the failing test, see it fail, make it pass.
- One concern per commit, with a message that says why. Run `pytest -q` before every commit.
- Bugs: reproduce first, find the root cause with evidence (logs, ffprobe, `yt-dlp -v`), then fix.
  No guess-and-check. After 3 failed fixes, stop and rethink the design.
- Keep the existing architecture and libraries unless the prompt says otherwise. No new dependency
  without a one-line justification in the PR.
- Don't change behaviour you weren't asked to change. Note it instead.

## Before saying "done"
- Run it for real: tests, the built app, a real conversion, screenshots of the UI.
- Paste the evidence (test output, timings, ffprobe lines, screenshot paths) in your summary.
- Report what failed or was skipped, plainly. "Unsigned because secrets are missing" is fine; silence isn't.
- Update README/CHANGELOG for anything a user would notice.
